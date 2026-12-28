import 'package:flutter_test/flutter_test.dart';
import 'package:humshelf/models/track.dart';

void main() {
  const server = 'https://music.example.com:8443/api/v1';

  String? thumbnail(String? value) =>
      Track.fromJson({'id': 't', 'title': 'T', 'thumbnail': value}, server: server).thumbnail;

  test('covers of own files are loaded from the server', () {
    expect(thumbnail('/api/v1/tracks/t/cover?v=1'), 'https://music.example.com:8443/api/v1/tracks/t/cover?v=1');
  });

  test('covers from YouTube and missing covers stay as they are', () {
    expect(thumbnail('https://i.ytimg.com/a.jpg'), 'https://i.ytimg.com/a.jpg');
    expect(thumbnail(null), isNull);
  });
}
