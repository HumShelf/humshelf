import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';

import '../models/track.dart';

/// Keeps tracks on the device, in the app's own folder, which needs no storage permission.
class DownloadService {
  static const _extensions = {
    'audio/mpeg': 'mp3',
    'audio/mp4': 'm4a',
    'audio/x-m4a': 'm4a',
    'audio/aac': 'aac',
    'audio/webm': 'webm',
    'audio/ogg': 'ogg',
    'audio/opus': 'opus',
    'audio/flac': 'flac',
    'audio/x-flac': 'flac',
  };
  static final _safeName = RegExp(r'^[A-Za-z0-9_-]+$');

  final http.Client _client;
  final Future<Directory> Function() _appDirectory;

  DownloadService({http.Client? client, Future<Directory> Function()? appDirectory})
    : _client = client ?? http.Client(),
      _appDirectory = appDirectory ?? getApplicationDocumentsDirectory;

  Future<Directory> _directory() async {
    final app = await _appDirectory();
    // Versions before 2.9.37 saved here, without a way to tell complete and partial files apart.
    final old = Directory('${app.path}/tracks');
    if (old.existsSync()) await old.delete(recursive: true);
    return Directory('${app.path}/downloads').create(recursive: true);
  }

  /// The YouTube id if there is one, because it is the same in search results and in lists.
  static String _name(Track track) {
    final name = track.remoteId ?? track.id;
    if (!_safeName.hasMatch(name)) throw FormatException('Unexpected track id', name);
    return name;
  }

  /// Path of the downloaded track, or null.
  Future<String?> localPath(Track track) async {
    try {
      final base = '${(await _directory()).path}/${_name(track)}';
      for (final extension in {..._extensions.values, 'audio'}) {
        final path = '$base.$extension';
        if (File(path).existsSync()) return path;
      }
    } on Exception catch (e) {
      debugPrint('HUMSHELF_DOWNLOAD: lookup failed for ${track.id}: $e');
    }
    return null;
  }

  /// Download a track and return its path. A file gets its final name only when it is complete.
  Future<String> download(Track track, Uri source) async {
    final existing = await localPath(track);
    if (existing != null) return existing;

    final response = await _client
        .send(http.Request('GET', source))
        .timeout(const Duration(seconds: 60));
    if (response.statusCode != 200) {
      throw HttpException('Download failed (HTTP ${response.statusCode})');
    }
    final type = (response.headers['content-type'] ?? '').split(';').first.trim().toLowerCase();
    final base = '${(await _directory()).path}/${_name(track)}';
    final partial = File('$base.part');
    try {
      await response.stream.timeout(const Duration(seconds: 60)).pipe(partial.openWrite());
      final size = await partial.length();
      final expected = response.contentLength;
      if (size == 0 || (expected != null && size != expected)) {
        throw const HttpException('The download is incomplete');
      }
      return (await partial.rename('$base.${_extensions[type] ?? 'audio'}')).path;
    } finally {
      if (partial.existsSync()) await partial.delete();
    }
  }
}
