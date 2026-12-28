import 'dart:async';

import 'package:audio_service/audio_service.dart';
import 'package:just_audio/just_audio.dart';

import '../models/track.dart';

/// What the playback logic needs from an audio player. Tests use a fake one.
abstract class TrackPlayer {
  Stream<Duration> get positionStream;
  Stream<Duration?> get durationStream;

  /// True while playing, and also while the next track is loading.
  Stream<bool> get playingStream;

  /// Fires when a track has played to its end.
  Stream<void> get completedStream;
  Stream<Object> get errorStream;
  Duration get position;

  /// Called by the buttons of the notification, lock screen and headset.
  set onSkipToNext(Future<void> Function() callback);
  set onSkipToPrevious(Future<void> Function() callback);

  /// Show [track] as loading and silence the previous one. [load] or [abandon] must follow.
  void announce(Track track);

  /// Keep the session alive while the next tracks are being chosen.
  void waitForNext();

  /// Load the audio of the announced track, and play it unless the user paused meanwhile.
  Future<void> load(Uri source, {Duration position = Duration.zero});

  /// Stop waiting for a track that cannot be loaded.
  Future<void> abandon();

  Future<void> play();
  Future<void> pause();

  /// End playback and remove the notification.
  Future<void> stop();
  Future<void> seek(Duration position);
}

/// Plays one track at a time and connects it to the system's media controls.
class MyAudioHandler extends BaseAudioHandler with SeekHandler implements TrackPlayer {
  final AudioPlayer _player = AudioPlayer();
  Future<void> Function()? _onSkipToNext;
  Future<void> Function()? _onSkipToPrevious;

  /// Between two tracks. The system still sees a playing session, because Android does not let an
  /// app in the background start one again.
  bool _loading = false;
  bool _wantsToPlay = false;
  int _generation = 0;

  MyAudioHandler() {
    _player.playbackEventStream.listen((_) => _broadcast(), onError: (Object _) {});
    _player.playingStream.listen((playing) {
      // Also changes when a phone call interrupts the music.
      if (!_loading) _wantsToPlay = playing;
      _broadcast();
    });
  }

  @override
  Stream<Duration> get positionStream => _player.positionStream.where((_) => !_loading);

  @override
  Stream<Duration?> get durationStream => _player.durationStream;

  @override
  Stream<bool> get playingStream => playbackState.map((state) => state.playing).distinct();

  @override
  Stream<void> get completedStream =>
      _player.processingStateStream.where((state) => state == ProcessingState.completed && !_loading);

  @override
  Stream<Object> get errorStream => _player.errorStream;

  @override
  Duration get position => _player.position;

  @override
  set onSkipToNext(Future<void> Function() callback) => _onSkipToNext = callback;

  @override
  set onSkipToPrevious(Future<void> Function() callback) => _onSkipToPrevious = callback;

  @override
  void announce(Track track) {
    mediaItem.add(
      MediaItem(
        id: track.id,
        album: track.album,
        title: track.title,
        artist: track.artist,
        duration: track.duration == null ? null : Duration(seconds: track.duration!),
        artUri: track.thumbnail == null ? null : Uri.tryParse(track.thumbnail!),
      ),
    );
    waitForNext();
    if (_player.playing && _player.processingState != ProcessingState.completed) {
      unawaited(_player.pause());
    }
  }

  @override
  void waitForNext() {
    _generation++;
    _loading = true;
    _wantsToPlay = true;
    _broadcast();
  }

  @override
  Future<void> load(Uri source, {Duration position = Duration.zero}) async {
    final generation = _generation;
    final duration = await _player.setAudioSource(
      source.isScheme('file') ? AudioSource.file(source.toFilePath()) : AudioSource.uri(source),
      initialPosition: position,
    );
    if (generation != _generation) return;
    _loading = false;
    final item = mediaItem.value;
    if (item != null && duration != null) mediaItem.add(item.copyWith(duration: duration));
    if (_wantsToPlay) unawaited(_player.play());
    _broadcast();
  }

  @override
  Future<void> abandon() async {
    _generation++;
    _loading = false;
    _wantsToPlay = false;
    await _player.pause();
    _broadcast();
  }

  @override
  Future<void> play() async {
    _wantsToPlay = true;
    _broadcast();
    if (_loading) return;
    if (_player.processingState == ProcessingState.completed) await _player.seek(Duration.zero);
    unawaited(_player.play());
  }

  @override
  Future<void> pause() async {
    _wantsToPlay = false;
    await _player.pause();
    _broadcast();
  }

  @override
  Future<void> seek(Duration position) => _player.seek(position);

  @override
  Future<void> stop() async {
    await abandon();
    await _player.stop();
    await super.stop();
  }

  @override
  Future<void> skipToNext() async => _onSkipToNext?.call();

  @override
  Future<void> skipToPrevious() async => _onSkipToPrevious?.call();

  void _broadcast() {
    final playing = _loading ? _wantsToPlay : _player.playing;
    playbackState.add(
      PlaybackState(
        controls: [
          MediaControl.skipToPrevious,
          if (playing) MediaControl.pause else MediaControl.play,
          MediaControl.stop,
          MediaControl.skipToNext,
        ],
        systemActions: const {MediaAction.seek, MediaAction.seekForward, MediaAction.seekBackward},
        androidCompactActionIndices: const [0, 1, 3],
        processingState: _loading
            ? AudioProcessingState.loading
            : switch (_player.processingState) {
                ProcessingState.idle => AudioProcessingState.idle,
                ProcessingState.loading => AudioProcessingState.loading,
                ProcessingState.buffering => AudioProcessingState.buffering,
                ProcessingState.ready => AudioProcessingState.ready,
                ProcessingState.completed => AudioProcessingState.completed,
              },
        playing: playing,
        updatePosition: _loading ? Duration.zero : _player.position,
        bufferedPosition: _loading ? Duration.zero : _player.bufferedPosition,
        speed: _player.speed,
      ),
    );
  }
}
