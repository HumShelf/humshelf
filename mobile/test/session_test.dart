// Starts the whole app with a fake player and server, to check when it shows the login screen.

import 'dart:convert';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:humshelf/logic/blocs/audio_player_bloc.dart';
import 'package:humshelf/logic/blocs/search_bloc.dart';
import 'package:humshelf/logic/blocs/session_cubit.dart';
import 'package:humshelf/main.dart';
import 'package:humshelf/repositories/api_client.dart';
import 'package:humshelf/repositories/auth_repository.dart';
import 'package:humshelf/repositories/track_repository.dart';
import 'package:humshelf/ui/screens/home_screen.dart';
import 'package:humshelf/ui/screens/login_screen.dart';

import 'fakes.dart';

const _saved = {'jwt_token': 'old', 'jwt_refresh_token': 'r1'};
const _user = {'id': '1', 'username': 'anna', 'email': 'anna@example.com', 'role': 'user'};

http.Response _json(Object body, [int status = 200]) => http.Response(jsonEncode(body), status);

void main() {
  late FakePlayer player;
  late AudioPlayerBloc audio;
  late ApiClient client;

  Future<void> startApp(
    WidgetTester tester, {
    required Map<String, String> storage,
    required Future<http.Response> Function(http.Request request) server,
  }) async {
    tester.view.physicalSize = const Size(1080, 2340);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    FlutterSecureStorage.setMockInitialValues({...storage});
    NavigationService.mainTabIndex.value = 0;

    client = ApiClient(baseUrl: 'https://music.example/api/v1', httpClient: MockClient(server));
    final auth = AuthRepository(apiClient: client);
    final tracks = TrackRepository(apiClient: client);
    final session = SessionCubit(auth);
    await session.restore();
    player = FakePlayer();
    audio = AudioPlayerBloc(repository: FakeRepository(), player: player, downloadService: FakeDownloads());
    await tester.pumpWidget(
      MultiRepositoryProvider(
        providers: [RepositoryProvider.value(value: auth), RepositoryProvider.value(value: tracks)],
        child: MultiBlocProvider(
          providers: [
            BlocProvider(create: (_) => session),
            BlocProvider(create: (_) => audio),
            BlocProvider(create: (_) => SearchBloc(trackRepository: tracks)),
          ],
          child: const HumShelfApp(),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets('asks for a login only if none is saved', (tester) async {
    await startApp(tester, storage: {}, server: (_) async => fail('nothing to ask the server'));
    expect(find.byType(LoginScreen), findsOneWidget);
    expect(find.byType(BottomNavigationBar), findsNothing);
  });

  testWidgets('continues with the saved login', (tester) async {
    await startApp(tester, storage: _saved, server: (_) async => _json(_user));
    expect(find.byType(HomeScreen), findsOneWidget);
    expect(find.byType(BottomNavigationBar), findsOneWidget);
  });

  testWidgets('starts without a connection, and can load the lists later', (tester) async {
    var online = false;
    await startApp(
      tester,
      storage: _saved,
      server: (_) async => online ? _json([]) : throw http.ClientException('offline'),
    );
    expect(find.byType(HomeScreen), findsOneWidget);
    expect(await client.getRefreshToken(), 'r1');

    await tester.tap(find.text('Library'));
    await tester.pumpAndSettle();
    expect(find.text('No connection to the server'), findsOneWidget);
    online = true;
    await tester.tap(find.text('Try again'));
    await tester.pumpAndSettle();
    expect(find.textContaining('created any playlists'), findsOneWidget);
  });

  testWidgets('a rejected login leads to the login screen', (tester) async {
    await startApp(tester, storage: _saved, server: (_) async => _json({}, 401));
    expect(find.byType(LoginScreen), findsOneWidget);
    expect(find.textContaining('Your login has expired'), findsOneWidget);
    expect(await client.getToken(), isNull);
  });

  testWidgets('a server error does not end the login', (tester) async {
    await startApp(
      tester,
      storage: _saved,
      server: (request) async => _json({}, request.url.path.endsWith('/auth/refresh') ? 503 : 401),
    );
    expect(find.byType(HomeScreen), findsOneWidget);
    expect(await client.getRefreshToken(), 'r1');
  });

  testWidgets('logging out works without a connection and leaves nothing behind', (tester) async {
    final revoked = <Object?>[];
    await startApp(
      tester,
      storage: _saved,
      server: (request) async {
        if (!request.url.path.endsWith('/auth/logout')) return _json(_user);
        revoked.add(jsonDecode(request.body));
        throw http.ClientException('offline');
      },
    );
    audio.add(PlayTrackEvent(track('a')));
    await tester.pumpAndSettle();
    expect(find.text('Title a'), findsOneWidget);

    await tester.tap(find.byTooltip('Account'));
    await tester.pumpAndSettle();
    expect(find.text('anna'), findsOneWidget);
    await tester.tap(find.text('Log out'));
    await tester.pumpAndSettle();

    expect(find.byType(LoginScreen), findsOneWidget);
    expect(find.text('Log out'), findsNothing);
    expect(find.text('Title a'), findsNothing);
    expect(player.stopped, 1);
    expect(revoked, [
      {'refresh_token': 'r1'},
    ]);
    expect(await client.getToken(), isNull);
    expect(await client.getRefreshToken(), isNull);
  });

  testWidgets('logging in opens the music', (tester) async {
    await startApp(
      tester,
      storage: {},
      server: (request) async => request.url.path.endsWith('/auth/token')
          ? _json({'access_token': 'a', 'refresh_token': 'r'})
          : _json(_user),
    );
    await tester.tap(find.text('Login'));
    await tester.pumpAndSettle();
    expect(find.byType(HomeScreen), findsOneWidget);
  });
}
