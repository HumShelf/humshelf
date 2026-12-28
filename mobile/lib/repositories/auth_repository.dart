import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:google_sign_in/google_sign_in.dart';
import 'package:http/http.dart' as http;
import '../models/user.dart';
import 'api_client.dart';

class AuthRepository {
  /// Web client id of the server this app was built for (GOOGLE_CLIENT_ID in its .env). Google accepts an app
  /// only if its signature is registered, so Google login exists only in apps that somebody builds for a server.
  static const _googleServerClientId = String.fromEnvironment('GOOGLE_SERVER_CLIENT_ID');

  static bool get supportsGoogle => _googleServerClientId.isNotEmpty;

  final ApiClient apiClient;
  final GoogleSignIn _googleSignIn = GoogleSignIn.instance;
  Future<void>? _googleSignInInit;

  AuthRepository({required this.apiClient});

  /// google_sign_in 7.x requires an explicit, one-time async initialize()
  /// before any other method on the singleton is used. Basic identity scopes
  /// (email/openid/profile) are inherent to [GoogleSignIn.authenticate] now,
  /// so they're no longer passed here — only serverClientId remains.
  Future<void> _ensureGoogleSignInInitialized() {
    return _googleSignInInit ??= _googleSignIn.initialize(serverClientId: _googleServerClientId);
  }

  /// Create an account. Throws an [ApiException] with the reason if the server refuses.
  Future<void> register({
    required String username,
    required String email,
    required String password,
  }) async {
    final response = await apiClient.post(
      '/auth/register',
      body: {'username': username, 'email': email, 'password': password},
      authenticated: false,
    );
    if (response.statusCode != 200) {
      throw ApiException.fromResponse(response, 'Registration failed');
    }
  }

  /// Log in with a password. Throws an [ApiException] with the reason if the server refuses.
  Future<User> loginWithEmail({
    required String username,
    required String password,
  }) async {
    final response = await apiClient.post(
      '/auth/token',
      body: {'username': username, 'password': password},
      authenticated: false,
      useFormData: true,
    );
    final tokens = _tokens(response, 'Login failed');
    await apiClient.saveTokenPair(tokens.access, tokens.refresh);
    try {
      final user = await getCurrentUser();
      if (user != null) return user;
    } on ApiException {
      await apiClient.deleteToken(); // Otherwise the next start would use a login that was reported as failed.
      rethrow;
    }
    await apiClient.deleteToken();
    throw const ApiException('Login failed');
  }

  /// Read the tokens of a login response, or throw the reason for a refused login.
  static ({String access, String refresh, Object? user}) _tokens(http.Response response, String fallback) {
    if (response.statusCode != 200) throw ApiException.fromResponse(response, fallback);
    final data = jsonDecode(response.body) as Map<String, dynamic>;
    return (
      access: data['access_token'] as String,
      refresh: data['refresh_token'] as String,
      user: data['user'],
    );
  }

  /// Log in with Google. Returns null if the user cancels, and throws an [ApiException] on failure.
  Future<User?> signIn() async {
    final String? idToken;
    try {
      await _ensureGoogleSignInInitialized();
      idToken = (await _googleSignIn.authenticate()).authentication.idToken;
    } on GoogleSignInException catch (e) {
      if (e.code == GoogleSignInExceptionCode.canceled) return null;
      throw const ApiException('Google sign-in failed');
    }
    if (idToken == null || idToken.isEmpty) throw const ApiException('Google sign-in failed');

    // Backend verifies ID tokens (same flow as web GSI). Do not use
    // /auth/callback here: server auth codes from the mobile SDK use a
    // different redirect than GOOGLE_REDIRECT_URI, so token exchange fails.
    final response = await apiClient.post(
      '/auth/google',
      body: {'id_token': idToken},
      authenticated: false,
    );
    final tokens = _tokens(response, 'Google sign-in failed');
    await apiClient.saveTokenPair(tokens.access, tokens.refresh);
    return User.fromJson(tokens.user as Map<String, dynamic>);
  }

  /// "Home Remote" pairing: exchange the PIN of a desktop on the LAN for tokens
  /// (docs/features-v7.md §6). [baseUrl] must include the /api/v1 suffix.
  ///
  /// The app switches to the desktop only if the PIN was accepted.
  Future<User> pairWithHomeServer({
    required String baseUrl,
    required String pin,
  }) async {
    final response = await apiClient.post(
      '/auth/pair',
      body: {'pin': pin},
      authenticated: false,
      server: baseUrl,
    );
    final tokens = _tokens(response, 'The PC did not accept the PIN');
    await apiClient.connectTo(baseUrl, access: tokens.access, refresh: tokens.refresh);
    return User.fromJson(tokens.user as Map<String, dynamic>);
  }

  Future<bool> hasSavedLogin() async => (await apiClient.getRefreshToken())?.isNotEmpty ?? false;

  /// Forget the login on this device. The server and Google are told in the background, because
  /// logging out must also work without a connection.
  Future<void> signOut() async {
    final refresh = await apiClient.getRefreshToken();
    await apiClient.deleteToken();
    if (refresh != null && refresh.isNotEmpty) {
      unawaited(
        _ignoreErrors(
          () => apiClient.post('/auth/logout', body: {'refresh_token': refresh}, authenticated: false),
        ),
      );
    }
    if (!supportsGoogle) return;
    unawaited(
      _ignoreErrors(() async {
        await _ensureGoogleSignInInitialized();
        await _googleSignIn.signOut();
      }),
    );
  }

  static Future<void> _ignoreErrors(Future<void> Function() action) async {
    try {
      await action();
    } catch (e) {
      debugPrint('HUMSHELF_SESSION: logout step failed: $e');
    }
  }

  Future<User?> getCurrentUser() async {
    final token = await apiClient.getToken();
    if (token == null) return null;

    final response = await apiClient.get('/auth/me');
    if (response.statusCode == 200) {
      return User.fromJson(jsonDecode(response.body));
    }
    return null;
  }
}
