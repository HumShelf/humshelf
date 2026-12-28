import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';

/// A failed request. [message] is meant for the user.
class ApiException implements Exception {
  final String message;
  final int? statusCode;

  const ApiException(this.message, {this.statusCode});

  /// Read the server's error text ({message, detail}, see error_handlers.py in the backend).
  factory ApiException.fromResponse(http.Response response, String fallback) {
    Object? message;
    try {
      final body = jsonDecode(response.body);
      if (body is Map) {
        final detail = body['detail'];
        message = (detail is Map ? detail['message'] : null) ?? body['message'];
      }
    } on FormatException {
      // Not from the app itself, for example an error page of the proxy.
    }
    return ApiException(message is String ? message : fallback, statusCode: response.statusCode);
  }

  @override
  String toString() => message;
}

class ApiClient {
  static const _kAccess = 'jwt_token';
  static const _kRefresh = 'jwt_refresh_token';
  static const _kBaseUrl = 'api_base_url';
  static const _timeout = Duration(seconds: 30);

  /// The server this app was built for. Empty if it was not built for one.
  final String defaultBaseUrl;

  /// The current server, or empty until the user has chosen one.
  String baseUrl;
  final http.Client _http;
  final _storage = const FlutterSecureStorage();
  Future<bool>? _refreshInProgress;

  /// Called when the server no longer accepts the saved login. The login has been deleted by then.
  void Function()? onLoginRejected;

  ApiClient({required String baseUrl, String? defaultBaseUrl, http.Client? httpClient})
    : baseUrl = baseUrl, // ignore: prefer_initializing_formals
      defaultBaseUrl = defaultBaseUrl ?? baseUrl,
      _http = httpClient ?? http.Client();

  bool get usesDefaultServer => baseUrl == defaultBaseUrl;

  /// The current server the way a user would type it.
  String get serverAddress {
    if (baseUrl.isEmpty) return '';
    final url = Uri.parse(baseUrl);
    return url.isScheme('https') ? url.authority : url.origin;
  }

  /// Turn an address typed by the user into a base URL, or return null if it is not usable. Without a scheme,
  /// addresses in the home network get http and all others https.
  static String? parseServer(String address) {
    final text = address.trim();
    if (text.isEmpty || text.contains(RegExp(r'\s'))) return null;
    final candidates = text.contains('://') ? [text] : ['http://$text', 'https://$text'];
    for (final candidate in candidates) {
      final url = Uri.tryParse(candidate);
      if (url == null || !isSafeUrl(url)) continue;
      return Uri(scheme: url.scheme, host: url.host, port: url.hasPort ? url.port : null, path: '/api/v1').toString();
    }
    return null;
  }

  /// Switch to the server the user has typed. A login saved for another server is useless there.
  Future<void> useServer(String url) async {
    if (url == baseUrl) return;
    await deleteToken();
    baseUrl = url;
    await _storage.write(key: _kBaseUrl, value: url);
  }

  /// Link that opens a track in the web player of the current server. On a public server the player is at
  /// example.com and the API at api.example.com (see DOMAIN in the backend).
  Uri trackLink(String trackId) {
    final server = Uri.parse(baseUrl);
    return Uri(
      scheme: server.scheme,
      host: server.host.replaceFirst(RegExp(r'^api\.'), ''),
      port: server.hasPort ? server.port : null,
      path: '/',
      queryParameters: {'track': trackId},
    );
  }

  /// The server the user has entered or paired with, if any (read at startup).
  static Future<String?> loadPersistedBaseUrl() => const FlutterSecureStorage().read(key: _kBaseUrl);

  /// Unencrypted HTTP is only acceptable inside the home network, where the desktop has no certificate.
  static bool isSafeUrl(Uri url) {
    if (url.isScheme('https')) return url.host.isNotEmpty;
    if (!url.isScheme('http') || url.host.isEmpty) return false;
    final host = url.host.toLowerCase();
    final address = InternetAddress.tryParse(host);
    if (address == null) return !host.contains('.') || host.endsWith('.local');
    if (address.isLoopback || address.isLinkLocal) return true;
    final bytes = address.rawAddress;
    if (address.type == InternetAddressType.IPv6) return bytes[0] & 0xfe == 0xfc;
    return bytes[0] == 10 ||
        (bytes[0] == 172 && bytes[1] >= 16 && bytes[1] < 32) ||
        (bytes[0] == 192 && bytes[1] == 168);
  }

  /// Switch to another server and remember it, together with the login that server returned.
  Future<void> connectTo(String url, {required String access, required String refresh}) async {
    baseUrl = url;
    await _storage.write(key: _kBaseUrl, value: url);
    await saveTokenPair(access, refresh);
  }

  /// Go back to the server this app was built for. The login of the other server is useless there.
  Future<void> useDefaultServer() async {
    baseUrl = defaultBaseUrl;
    await _storage.delete(key: _kBaseUrl);
    await deleteToken();
  }

  Future<String?> getToken() => _storage.read(key: _kAccess);

  Future<String?> getRefreshToken() => _storage.read(key: _kRefresh);

  Future<void> saveTokenPair(String access, String refresh) async {
    await _storage.write(key: _kAccess, value: access);
    await _storage.write(key: _kRefresh, value: refresh);
  }

  Future<void> deleteToken() async {
    await _storage.delete(key: _kAccess);
    await _storage.delete(key: _kRefresh);
  }

  /// Requests that fail together share one refresh, because a refresh token works only once.
  Future<bool> _tryRefresh() =>
      _refreshInProgress ??= _refresh().whenComplete(() => _refreshInProgress = null);

  Future<bool> _refresh() async {
    final refresh = await getRefreshToken();
    if (refresh == null || refresh.isEmpty) return false;
    final response = await _http
        .post(
          Uri.parse('$baseUrl/auth/refresh'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({'refresh_token': refresh}),
        )
        .timeout(_timeout);
    // The user has logged out or in again while the request was on its way.
    if (await getRefreshToken() != refresh) return false;
    if (response.statusCode == 401) {
      await deleteToken();
      onLoginRejected?.call();
    }
    if (response.statusCode != 200) return false;
    final data = jsonDecode(response.body) as Map<String, dynamic>;
    await saveTokenPair(data['access_token'] as String, data['refresh_token'] as String);
    return true;
  }

  /// Send a request, and once more if the login had expired and could be renewed.
  Future<http.Response> _send(
    String endpoint,
    http.BaseRequest Function(Uri url) build, {
    required bool authenticated,
    String? server,
    Duration timeout = _timeout,
  }) async {
    final base = server ?? baseUrl;
    if (base.isEmpty) throw const ApiException('Enter the address of your server');
    final url = Uri.parse('$base$endpoint');
    if (!isSafeUrl(url)) {
      throw const ApiException('Unencrypted connections are only allowed in your home network');
    }
    Future<http.Response> attempt(String? token) async {
      final request = build(url);
      if (token != null) request.headers['Authorization'] = 'Bearer $token';
      return http.Response.fromStream(await _http.send(request));
    }

    try {
      final token = authenticated ? await getToken() : null;
      final response = await attempt(token).timeout(timeout);
      if (!authenticated || response.statusCode != 401) return response;
      // Another request may have renewed the login while this one was on its way.
      final renewed = await getToken() != token || await _tryRefresh();
      return renewed ? await attempt(await getToken()).timeout(timeout) : response;
    } on TimeoutException {
      throw const ApiException('The server does not respond');
    } on SocketException {
      throw const ApiException('No connection to the server');
    } on http.ClientException {
      throw const ApiException('No connection to the server');
    }
  }

  Future<http.Response> get(String endpoint, {bool authenticated = true}) =>
      _send(endpoint, (url) => http.Request('GET', url), authenticated: authenticated);

  Future<http.Response> delete(String endpoint, {bool authenticated = true}) =>
      _send(endpoint, (url) => http.Request('DELETE', url), authenticated: authenticated);

  /// [server] sends the request to another server than the current one, without switching to it.
  Future<http.Response> post(
    String endpoint, {
    Map<String, dynamic>? body,
    bool authenticated = true,
    bool useFormData = false,
    String? server,
    Duration timeout = _timeout,
  }) => _send(
    endpoint,
    (url) {
      final request = http.Request('POST', url);
      if (useFormData) {
        request.bodyFields = {for (final entry in (body ?? {}).entries) entry.key: '${entry.value}'};
      } else {
        request.headers['Content-Type'] = 'application/json';
        if (body != null) request.body = jsonEncode(body);
      }
      return request;
    },
    authenticated: authenticated,
    server: server,
    timeout: timeout,
  );

  Future<http.Response> postMultipart(
    String endpoint, {
    required String fileField,
    required Uint8List fileBytes,
    required String filename,
    required String mimeType,
    Duration timeout = _timeout,
  }) => _send(
    endpoint,
    (url) => http.MultipartRequest('POST', url)
      ..files.add(
        http.MultipartFile.fromBytes(
          fileField,
          fileBytes,
          filename: filename,
          contentType: MediaType.parse(mimeType),
        ),
      ),
    authenticated: true,
    timeout: timeout,
  );
}
