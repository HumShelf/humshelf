import 'dart:async';

import 'package:humshelf/logic/audio_handler.dart';
import 'package:humshelf/models/track.dart';
import 'package:humshelf/repositories/api_client.dart';
import 'package:humshelf/repositories/track_repository.dart';
import 'package:humshelf/services/download_service.dart';

Track track(String id) => Track(id: id, title: 'Title $id', sourceType: 'youtube', remoteId: 'yt-$id', duration: 100);

/// Records what it is asked to play. Tests send its events by hand.
class FakePlayer implements TrackPlayer {
  final positions = StreamController<Duration>.broadcast(sync: true);
  final playing = StreamController<bool>.broadcast(sync: true);
  final completed = StreamController<void>.broadcast(sync: true);
  final errors = StreamController<Object>.broadcast(sync: true);
  final loaded = <String>[];
  final loadPositions = <Duration>[];
  final seeks = <Duration>[];
  int abandoned = 0;
  int stopped = 0;
  Future<void> Function()? skipToNext;

  @override
  Stream<Duration> get positionStream => positions.stream;
  @override
  Stream<Duration?> get durationStream => const Stream.empty();
  @override
  Stream<bool> get playingStream => playing.stream;
  @override
  Stream<void> get completedStream => completed.stream;
  @override
  Stream<Object> get errorStream => errors.stream;
  @override
  Duration get position => Duration.zero;
  @override
  set onSkipToNext(Future<void> Function() callback) => skipToNext = callback;
  @override
  set onSkipToPrevious(Future<void> Function() callback) {}
  @override
  void announce(Track track) => playing.add(true);
  @override
  void waitForNext() {}
  @override
  Future<void> load(Uri source, {Duration position = Duration.zero}) async {
    loaded.add(source.pathSegments.last);
    loadPositions.add(position);
  }

  @override
  Future<void> abandon() async {
    abandoned++;
    playing.add(false);
  }

  @override
  Future<void> play() async => playing.add(true);
  @override
  Future<void> pause() async => playing.add(false);
  @override
  Future<void> stop() async {
    stopped++;
    playing.add(false);
  }

  @override
  Future<void> seek(Duration position) async => seeks.add(position);
}

class FakeRepository extends TrackRepository {
  final links = <String>[];
  final played = <String>[];
  final unavailable = <String>{};
  final slow = <String, Completer<void>>{};
  List<Track> suggestions = [];

  FakeRepository() : super(apiClient: ApiClient(baseUrl: 'https://test/api/v1'));

  @override
  Future<Uri> getStreamUrl(String trackId) async {
    links.add(trackId);
    await slow[trackId]?.future;
    if (unavailable.contains(trackId)) throw const ApiException('not available');
    return Uri.parse('https://test/stream/$trackId');
  }

  @override
  Future<void> playTrack(String trackId) async => played.add(trackId);
  @override
  Future<void> prefetch(String trackId) async {}
  @override
  Future<void> saveToLibrary(String trackId) async {}
  @override
  Future<List<Track>> getAiShuffle(List<String> trackIds) async => suggestions;
}

class FakeDownloads extends DownloadService {
  final files = <String, String>{};

  @override
  Future<String?> localPath(Track track) async => files[track.id];
  @override
  Future<String> download(Track track, Uri source) async => files[track.id] = '/downloads/${track.id}.webm';
}
