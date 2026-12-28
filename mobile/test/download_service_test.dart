import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:humshelf/models/track.dart';
import 'package:humshelf/services/download_service.dart';

import 'fakes.dart';

void main() {
  final source = Uri.parse('https://test/stream');
  late Directory app;

  setUp(() => app = Directory.systemTemp.createTempSync('humshelf-test'));
  tearDown(() => app.deleteSync(recursive: true));

  DownloadService service(http.Client client) => DownloadService(client: client, appDirectory: () async => app);
  List<String> files() => Directory('${app.path}/downloads').listSync().map((f) => f.uri.pathSegments.last).toList();

  test('a download is found after a restart, under the right file type', () async {
    final client = MockClient((_) async => http.Response('audio', 200, headers: {'content-type': 'audio/webm'}));
    final path = await service(client).download(track('a'), source);
    expect(files(), ['yt-a.webm']);

    final restarted = service(MockClient((_) async => fail('must not download again')));
    expect(await restarted.localPath(track('a')), path);
    expect(await restarted.download(track('a'), source), path);
    // Search results use the YouTube id as id; lists use the internal one.
    expect(await restarted.localPath(Track(id: 'yt-a', title: '', sourceType: 'youtube')), path);
    expect(await restarted.localPath(track('b')), isNull);
  });

  test('an interrupted download leaves nothing behind', () async {
    final broken = [
      MockClient.streaming((_, _) async => http.StreamedResponse(Stream.value([1, 2, 3]), 200, contentLength: 10)),
      MockClient.streaming(
        (_, _) async => http.StreamedResponse(
          Stream.fromFutures([Future.value([1]), Future.error(http.ClientException('lost'))]),
          200,
        ),
      ),
      MockClient((_) async => http.Response('error', 503)),
    ];
    for (final client in broken) {
      final downloads = service(client);
      await expectLater(downloads.download(track('a'), source), throwsA(isA<Exception>()));
      expect(await downloads.localPath(track('a')), isNull);
      expect(files(), isEmpty);
    }
  });

  test('ids cannot leave the download folder', () async {
    final bad = Track(id: '../../x', title: '', sourceType: 'local');
    final downloads = service(MockClient((_) async => http.Response('x', 200)));
    expect(await downloads.localPath(bad), isNull);
    await expectLater(downloads.download(bad, source), throwsFormatException);
  });
}
