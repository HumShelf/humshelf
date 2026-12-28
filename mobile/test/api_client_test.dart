import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:humshelf/repositories/api_client.dart';
import 'package:humshelf/repositories/auth_repository.dart';

const _default = 'https://music.example/api/v1';
const _desktop = 'http://192.168.1.5:8000/api/v1';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => FlutterSecureStorage.setMockInitialValues({'jwt_token': 'old', 'jwt_refresh_token': 'r1'}));

  http.Response json(Object body, [int status = 200]) => http.Response(jsonEncode(body), status);
  final desktopLogin = {
    'access_token': 'a',
    'refresh_token': 'r',
    'user': {'id': 'local', 'username': 'local', 'email': 'local@localhost'},
  };

  test('requests with an expired login share one refresh', () async {
    var refreshes = 0;
    final client = ApiClient(
      baseUrl: _default,
      httpClient: MockClient((request) async {
        if (request.url.path.endsWith('/auth/refresh')) {
          refreshes++;
          return json({'access_token': 'new', 'refresh_token': 'r2'});
        }
        return json({}, request.headers['Authorization'] == 'Bearer new' ? 200 : 401);
      }),
    );
    final responses = await Future.wait([for (var i = 0; i < 4; i++) client.get('/tracks/liked')]);
    expect(responses.map((r) => r.statusCode), everyElement(200));
    expect(refreshes, 1);
    expect(await client.getRefreshToken(), 'r2');
  });

  test('a refresh that ends after logging out does not log in again', () async {
    late final ApiClient client;
    client = ApiClient(
      baseUrl: _default,
      httpClient: MockClient((request) async {
        if (!request.url.path.endsWith('/auth/refresh')) return json({}, 401);
        await client.deleteToken();
        return json({'access_token': 'new', 'refresh_token': 'r2'});
      }),
    );
    expect((await client.get('/x')).statusCode, 401);
    expect(await client.getToken(), isNull);
    expect(await client.getRefreshToken(), isNull);
  });

  test('a wrong PIN leaves the server and login unchanged', () async {
    final client = ApiClient(
      baseUrl: _default,
      httpClient: MockClient((_) async => json({'message': 'Invalid PIN', 'detail': null}, 401)),
    );
    final auth = AuthRepository(apiClient: client);
    await expectLater(
      auth.pairWithHomeServer(baseUrl: _desktop, pin: '1'),
      throwsA(isA<ApiException>().having((e) => e.message, 'message', 'Invalid PIN')),
    );
    expect(client.usesDefaultServer, isTrue);
    expect(await ApiClient.loadPersistedBaseUrl(), isNull);
    expect(await client.getToken(), 'old');
  });

  test('pairing switches the server, and the default server can be restored', () async {
    final client = ApiClient(
      baseUrl: _default,
      httpClient: MockClient((request) async {
        expect(request.url.host, '192.168.1.5');
        return json(desktopLogin);
      }),
    );
    await AuthRepository(apiClient: client).pairWithHomeServer(baseUrl: _desktop, pin: '1');
    expect(client.baseUrl, _desktop);
    expect(await ApiClient.loadPersistedBaseUrl(), _desktop);

    await client.useDefaultServer();
    expect(client.baseUrl, _default);
    expect(await ApiClient.loadPersistedBaseUrl(), isNull);
    expect(await client.getToken(), isNull);
  });

  test('connection problems get a readable message', () async {
    final client = ApiClient(
      baseUrl: _default,
      httpClient: MockClient((_) async => throw http.ClientException('x')),
    );
    await expectLater(client.get('/x'), throwsA(isA<ApiException>()));
  });

  test('track links lead to the web player of the current server', () {
    String link(String baseUrl, [String id = 'abc']) => ApiClient(baseUrl: baseUrl).trackLink(id).toString();
    expect(link('https://api.music.example/api/v1'), 'https://music.example/?track=abc');
    expect(link(_default), 'https://music.example/?track=abc');
    expect(link(_desktop), 'http://192.168.1.5:8000/?track=abc');
    expect(Uri.parse(link(_default, 'a&b #1')).queryParameters, {'track': 'a&b #1'});
  });

  test('plain HTTP is limited to the home network', () {
    for (final url in [
      'https://music.example', 'http://192.168.1.5:8000', 'http://10.0.0.1', 'http://172.16.0.1', 'http://127.0.0.1',
      'http://localhost', 'http://desktop.local', 'http://desktop', 'http://[fd00::1]', 'http://[fe80::1]',
    ]) {
      expect(ApiClient.isSafeUrl(Uri.parse(url)), isTrue, reason: url);
    }
    for (final url in [
      'http://music.example', 'http://8.8.8.8', 'http://172.32.0.1', 'http://[2001:db8::1]', 'ftp://10.0.0.1',
      'http://local.example', '',
    ]) {
      expect(ApiClient.isSafeUrl(Uri.parse(url)), isFalse, reason: url);
    }
  });

  test('a typed server address becomes a base URL', () {
    const expected = {
      'music.example': 'https://music.example/api/v1',
      ' https://music.example/ ': 'https://music.example/api/v1',
      'https://music.example/api/v1': 'https://music.example/api/v1',
      'music.example:8443': 'https://music.example:8443/api/v1',
      '192.168.1.5:8000': 'http://192.168.1.5:8000/api/v1',
      'raspberrypi:8000': 'http://raspberrypi:8000/api/v1',
      'http://music.example': null,
      'ftp://music.example': null,
      'two words': null,
      '': null,
    };
    expected.forEach((address, url) => expect(ApiClient.parseServer(address), url, reason: address));
  });

  test('switching to another server forgets the login', () async {
    final client = ApiClient(baseUrl: _default, httpClient: MockClient((_) async => json({})));
    await client.useServer(_default);
    expect(await client.getToken(), 'old');
    await client.useServer(_desktop);
    expect(await client.getToken(), isNull);
    expect(client.serverAddress, 'http://192.168.1.5:8000');
    expect(await ApiClient.loadPersistedBaseUrl(), _desktop);
  });

  test('without a server, requests ask for one', () async {
    final client = ApiClient(baseUrl: '', httpClient: MockClient((_) async => fail('must not be sent')));
    expect(client.serverAddress, '');
    await expectLater(
      client.get('/x'),
      throwsA(isA<ApiException>().having((e) => e.message, 'message', contains('address of your server'))),
    );
  });

  test('requests over an unsafe address are not sent', () async {
    final client = ApiClient(
      baseUrl: 'http://music.example/api/v1',
      httpClient: MockClient((_) async => fail('must not be sent')),
    );
    await expectLater(client.get('/x'), throwsA(isA<ApiException>()));
  });
}
