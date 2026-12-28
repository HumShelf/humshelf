import 'dart:async';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:humshelf/logic/blocs/audio_player_bloc.dart';

import 'fakes.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late FakePlayer player;
  late FakeRepository repository;
  late FakeDownloads downloads;
  late AudioPlayerBloc bloc;

  setUp(() {
    FlutterSecureStorage.setMockInitialValues({'jwt_token': 'token'});
    player = FakePlayer();
    repository = FakeRepository();
    downloads = FakeDownloads();
    bloc = AudioPlayerBloc(repository: repository, player: player, downloadService: downloads);
  });
  tearDown(() => bloc.close());

  Future<void> settle() => pumpEventQueue(times: 50);
  Future<void> send(AudioPlayerEvent event) async {
    bloc.add(event);
    await settle();
  }

  Future<void> finishTrack() async {
    player.completed.add(null);
    await settle();
  }

  test('requests each link only when its track is needed', () async {
    await send(PlayPlaylistEvent([track('a'), track('b'), track('c')]));
    expect(repository.links, ['yt-a']);

    player.positions.add(const Duration(seconds: 50));
    await settle();
    expect(repository.links, ['yt-a']);

    player.positions.add(const Duration(seconds: 85));
    await settle();
    expect(repository.links, ['yt-a', 'yt-b']);

    await finishTrack();
    expect(player.loaded, ['yt-a', 'yt-b']);
    expect(repository.links, ['yt-a', 'yt-b'], reason: 'the prepared link is used');
    expect(repository.played, ['a', 'b']);
    expect(bloc.state.currentTrack!.id, 'b');
  });

  test('queued tracks are played, in the displayed order', () async {
    await send(PlayPlaylistEvent([track('a'), track('b')]));
    await send(AddToQueueEvent(track('last')));
    await send(AddToQueueEvent(track('next'), playNext: true));
    for (var i = 0; i < 3; i++) {
      await finishTrack();
      expect(bloc.state.currentTrack!.id, bloc.state.queue.current!.id);
    }
    expect(player.loaded, ['yt-a', 'yt-next', 'yt-b', 'yt-last']);
  });

  test('adding to an empty queue starts playing', () async {
    await send(AddToQueueEvent(track('a')));
    expect(player.loaded, ['yt-a']);
  });

  test('the newest tap wins, even if an older link arrives later', () async {
    final slow = repository.slow['yt-a'] = Completer<void>();
    await send(PlayTrackEvent(track('a')));
    await send(PlayTrackEvent(track('b')));
    slow.complete();
    await settle();
    expect(player.loaded, ['yt-b']);
    expect(bloc.state.currentTrack!.id, 'b');
  });

  test('skips an unavailable track and says so', () async {
    repository.unavailable.add('yt-a');
    await send(PlayPlaylistEvent([track('a'), track('b')]));
    expect(player.loaded, ['yt-b']);
    expect(bloc.state.errorMessage, 'Could not play "Title a": not available');
  });

  test('stops after three failures in a row', () async {
    final tracks = [for (var i = 0; i < 10; i++) track('$i')];
    repository.unavailable.addAll(tracks.map((t) => t.remoteId!));
    await send(PlayPlaylistEvent(tracks));
    expect(repository.links.length, 3);
    expect(player.abandoned, 1);
    expect(bloc.state.isPlaying, isFalse);
  });

  test('continues at the same position with a new link after an error', () async {
    await send(PlayPlaylistEvent([track('a'), track('b')]));
    player.positions.add(const Duration(seconds: 40));
    player.errors.add('403');
    await settle();
    expect(player.loaded, ['yt-a', 'yt-a']);
    expect(player.loadPositions.last, const Duration(seconds: 40));
    expect(repository.played, ['a'], reason: 'a retry is not another play');

    player.errors.add('403');
    await settle();
    expect(player.loaded.last, 'yt-b');
    expect(bloc.state.errorMessage, contains('Title a'));
  });

  test('previous restarts the track, or goes back near its start', () async {
    await send(PlayPlaylistEvent([track('a'), track('b')]));
    await send(SkipNextEvent());
    player.positions.add(const Duration(seconds: 30));
    await send(SkipPreviousEvent());
    expect(player.seeks, [Duration.zero]);
    player.positions.add(const Duration(seconds: 1));
    await send(SkipPreviousEvent());
    expect(bloc.state.currentTrack!.id, 'a');
  });

  test('buttons of the notification use the queue', () async {
    await send(PlayPlaylistEvent([track('a'), track('b')]));
    await player.skipToNext!();
    await settle();
    expect(player.loaded.last, 'yt-b');
  });

  test('AI Shuffle follows the end of the queue', () async {
    repository.suggestions = [track('s')];
    await send(PlayTrackEvent(track('a')));
    await finishTrack();
    expect(player.loaded, ['yt-a', 'yt-s']);

    repository.suggestions = [];
    await finishTrack();
    expect(player.abandoned, 1);
    expect(bloc.state.errorMessage, 'AI Shuffle found no tracks');
  });

  test('stopping forgets the queue, also while a track is loading', () async {
    await send(PlayPlaylistEvent([track('a'), track('b')]));
    final slow = repository.slow['yt-b'] = Completer<void>();
    await send(SkipNextEvent());
    await send(StopPlaybackEvent());
    slow.complete();
    await settle();
    expect(player.stopped, 1);
    expect(player.loaded, ['yt-a']);
    expect(bloc.state.currentTrack, isNull);
    expect(bloc.state.queue.current, isNull);
  });

  test('a saved track is played from the device, also after a restart', () async {
    await send(PlayTrackEvent(track('a')));
    await send(SaveTrackToLibraryEvent(track('a')));
    expect(bloc.state.currentTrack!.localPath, '/downloads/a.webm');

    repository.links.clear();
    await send(PlayTrackEvent(track('a')));
    expect(repository.links, isEmpty);
    expect(player.loaded.last, 'a.webm');
    expect(bloc.state.currentTrack!.localPath, '/downloads/a.webm');
  });
}
