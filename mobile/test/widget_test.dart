// Checks the login screen on its own. The full app also needs the system's audio service, which does not
// exist in tests.

import 'dart:convert';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:humshelf/logic/blocs/session_cubit.dart';
import 'package:humshelf/repositories/api_client.dart';
import 'package:humshelf/repositories/auth_repository.dart';
import 'package:humshelf/ui/screens/login_screen.dart';

void main() {
  Future<ApiClient> pumpLogin(
    WidgetTester tester, {
    required String baseUrl,
    String defaultBaseUrl = 'https://music.example/api/v1',
    List<Uri>? requests,
  }) async {
    // Default test surface (800x600) is smaller than a real phone and
    // overflows this form; use a representative phone-sized viewport.
    tester.view.physicalSize = const Size(1080, 2340);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    FlutterSecureStorage.setMockInitialValues({});

    final client = ApiClient(
      baseUrl: baseUrl,
      defaultBaseUrl: defaultBaseUrl,
      httpClient: MockClient((request) async {
        requests?.add(request.url);
        return http.Response(jsonEncode({'message': 'Registration is closed', 'detail': null}), 403);
      }),
    );
    final auth = AuthRepository(apiClient: client);
    await tester.pumpWidget(
      RepositoryProvider.value(
        value: auth,
        child: BlocProvider(
          create: (_) => SessionCubit(auth),
          child: const MaterialApp(home: LoginScreen()),
        ),
      ),
    );
    return client;
  }

  testWidgets('shows why the server refused a registration', (tester) async {
    await pumpLogin(tester, baseUrl: 'https://music.example/api/v1');
    expect(find.text('Your music, your space.'), findsOneWidget);
    expect(find.text('Use the default server'), findsNothing);

    await tester.tap(find.text('Create an account'));
    await tester.pump();
    await tester.tap(find.text('Register'));
    await tester.pumpAndSettle();
    expect(find.text('Registration is closed'), findsOneWidget);
  });

  testWidgets('offers a way back from a paired server', (tester) async {
    final client = await pumpLogin(tester, baseUrl: 'http://192.168.1.5:8000/api/v1');
    expect(find.text('http://192.168.1.5:8000'), findsOneWidget);
    await tester.tap(find.text('Use the default server'));
    await tester.pumpAndSettle();
    expect(client.usesDefaultServer, isTrue);
    expect(find.text('music.example'), findsOneWidget);
    expect(find.text('Use the default server'), findsNothing);
  });

  testWidgets('asks for a server if the app was not built for one', (tester) async {
    final requests = <Uri>[];
    final client = await pumpLogin(tester, baseUrl: '', defaultBaseUrl: '', requests: requests);
    expect(find.text('Use the default server'), findsNothing);
    expect(find.text('Sign in with Google'), findsNothing);

    await tester.tap(find.text('Login'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Enter the address of your server'), findsOneWidget);
    expect(requests, isEmpty);

    await tester.enterText(find.widgetWithText(TextField, 'Server, e.g. music.example.com'), 'my.example');
    await tester.tap(find.text('Login'));
    await tester.pumpAndSettle();
    expect(requests.single.toString(), 'https://my.example/api/v1/auth/token');
    expect(client.baseUrl, 'https://my.example/api/v1');
    expect(await ApiClient.loadPersistedBaseUrl(), 'https://my.example/api/v1');
  });
}
