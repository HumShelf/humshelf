import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../models/user.dart';
import '../../repositories/api_client.dart';
import '../../repositories/auth_repository.dart';

class SessionState {
  final bool isLoggedIn;

  /// Null while logged out, and until the server has answered after a start with a saved login.
  final User? user;

  /// Why the user has to log in again.
  final String? message;

  const SessionState.loggedOut({this.message}) : isLoggedIn = false, user = null;
  const SessionState.loggedIn([this.user]) : isLoggedIn = true, message = null;
}

/// Decides whether the app shows the login screen or the music.
class SessionCubit extends Cubit<SessionState> {
  final AuthRepository _auth;

  SessionCubit(this._auth) : super(const SessionState.loggedOut()) {
    _auth.apiClient.onLoginRejected = () {
      if (state.isLoggedIn) {
        emit(const SessionState.loggedOut(message: 'Your login has expired. Please log in again.'));
      }
    };
  }

  /// Continue with the saved login. Does not wait for the server, so the app also starts without a connection.
  Future<void> restore() async {
    try {
      if (!await _auth.hasSavedLogin()) return;
    } on PlatformException catch (e) {
      debugPrint('HUMSHELF_SESSION: cannot read the saved login: $e');
      return;
    }
    emit(const SessionState.loggedIn());
    unawaited(loadUser());
  }

  /// Ask the server who is logged in. If it rejects the login, [ApiClient.onLoginRejected] ends the session.
  Future<void> loadUser() async {
    final before = state;
    try {
      final user = await _auth.getCurrentUser();
      if (user != null && !isClosed && identical(state, before)) emit(SessionState.loggedIn(user));
    } on ApiException catch (e) {
      debugPrint('HUMSHELF_SESSION: cannot load the user: $e');
    }
  }

  void loggedIn(User user) => emit(SessionState.loggedIn(user));

  Future<void> logOut() async {
    await _auth.signOut();
    emit(const SessionState.loggedOut());
  }

  @override
  Future<void> close() {
    _auth.apiClient.onLoginRejected = null;
    return super.close();
  }
}
