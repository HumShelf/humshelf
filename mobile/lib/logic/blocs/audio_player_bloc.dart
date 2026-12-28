import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../models/track.dart';
import '../../repositories/api_client.dart';
import '../../repositories/track_repository.dart';
import '../../services/download_service.dart';
import '../audio_handler.dart';
import '../play_queue.dart';

// ─── Events ───────────────────────────────────────────────────────────────────

abstract class AudioPlayerEvent {}

class PlayTrackEvent extends AudioPlayerEvent {
  final Track track;
  PlayTrackEvent(this.track);
}

class AddToQueueEvent extends AudioPlayerEvent {
  final Track track;
  final bool playNext;
  AddToQueueEvent(this.track, {this.playNext = false});
}

class PauseTrack extends AudioPlayerEvent {}

class ResumeTrack extends AudioPlayerEvent {}

/// Stop and forget the queue, for example after logging out.
class StopPlaybackEvent extends AudioPlayerEvent {}

class SkipNextEvent extends AudioPlayerEvent {}

class SkipPreviousEvent extends AudioPlayerEvent {}

class SeekTrackEvent extends AudioPlayerEvent {
  final Duration position;
  SeekTrackEvent(this.position);
}

class UpdateTrackLikedStatus extends AudioPlayerEvent {
  final String trackId;
  final bool isLiked;
  UpdateTrackLikedStatus(this.trackId, this.isLiked);
}

class PlayPlaylistEvent extends AudioPlayerEvent {
  final List<Track> tracks;
  PlayPlaylistEvent(this.tracks);
}

/// Fetch AI suggestions and play them as the next queue.
class TriggerAiShuffleEvent extends AudioPlayerEvent {}

/// Save a track to the server's library and download it to the device.
class SaveTrackToLibraryEvent extends AudioPlayerEvent {
  final Track track;
  SaveTrackToLibraryEvent(this.track);
}

// Internal events — not exposed to UI
class _UpdatePosition extends AudioPlayerEvent {
  final Duration position;
  _UpdatePosition(this.position);
}

class _UpdateDuration extends AudioPlayerEvent {
  final Duration duration;
  _UpdateDuration(this.duration);
}

class _UpdatePlaying extends AudioPlayerEvent {
  final bool isPlaying;
  _UpdatePlaying(this.isPlaying);
}

class _TrackCompleted extends AudioPlayerEvent {
  final int requestId;
  _TrackCompleted(this.requestId);
}

class _PlaybackFailed extends AudioPlayerEvent {
  final Object error;
  _PlaybackFailed(this.error);
}

// ─── State ────────────────────────────────────────────────────────────────────

class AudioPlayerState {
  final Track? currentTrack;
  final PlayQueue queue;
  final bool isPlaying;
  final Duration position;
  final Duration duration;

  /// Message for the user. Stays until something else is played or started.
  final String? errorMessage;
  final bool isAiShuffling;
  final bool isSavingToLibrary;

  const AudioPlayerState({
    this.currentTrack,
    this.queue = const PlayQueue.empty(),
    this.isPlaying = false,
    this.position = Duration.zero,
    this.duration = Duration.zero,
    this.errorMessage,
    this.isAiShuffling = false,
    this.isSavingToLibrary = false,
  });

  AudioPlayerState copyWith({
    Track? currentTrack,
    PlayQueue? queue,
    bool? isPlaying,
    Duration? position,
    Duration? duration,
    String? errorMessage,
    bool clearError = false,
    bool? isAiShuffling,
    bool? isSavingToLibrary,
  }) {
    return AudioPlayerState(
      currentTrack: currentTrack ?? this.currentTrack,
      queue: queue ?? this.queue,
      isPlaying: isPlaying ?? this.isPlaying,
      position: position ?? this.position,
      duration: duration ?? this.duration,
      errorMessage: errorMessage ?? (clearError ? null : this.errorMessage),
      isAiShuffling: isAiShuffling ?? this.isAiShuffling,
      isSavingToLibrary: isSavingToLibrary ?? this.isSavingToLibrary,
    );
  }
}

/// A stream link requested shortly before the current track ends.
class _PreparedLink {
  static const _maxAge = Duration(minutes: 5);

  final String trackId;
  final Uri uri;
  final DateTime _createdAt = DateTime.now();

  _PreparedLink(this.trackId, this.uri);

  bool isFor(Track track) => trackId == track.id && DateTime.now().difference(_createdAt) < _maxAge;
}

// ─── Bloc ─────────────────────────────────────────────────────────────────────

/// Owns the play queue. The player only ever knows the current track, and each stream link is
/// requested right before it is needed, because links expire after a few minutes.
class AudioPlayerBloc extends Bloc<AudioPlayerEvent, AudioPlayerState> {
  static const _lockChannel = MethodChannel('io.github.humshelf/locks');
  static const _prepareBeforeEnd = Duration(seconds: 20);
  static const _restartAfter = Duration(seconds: 3);
  static const _maxFailuresInARow = 3;

  final TrackPlayer player;
  final TrackRepository trackRepository;
  final DownloadService downloads;
  final List<StreamSubscription<Object?>> _subscriptions = [];

  /// Identifies the newest request to play something; older ones stop when they notice.
  int _requestId = 0;

  /// The request whose audio was loaded successfully.
  int _loadedId = 0;
  bool _retried = false;
  bool _preparing = false;
  _PreparedLink? _prepared;

  AudioPlayerBloc({
    required TrackRepository repository,
    required this.player,
    DownloadService? downloadService,
  }) : trackRepository = repository,
       downloads = downloadService ?? DownloadService(),
       super(const AudioPlayerState()) {
    on<PlayTrackEvent>((event, emit) => _start(PlayQueue([event.track]), emit));
    on<PlayPlaylistEvent>((event, emit) async {
      if (event.tracks.isNotEmpty) await _start(PlayQueue(event.tracks), emit);
    });
    on<AddToQueueEvent>(_onAddToQueue);
    on<SkipNextEvent>((event, emit) async {
      final next = state.queue.next();
      if (next != null) await _start(next, emit);
    });
    on<SkipPreviousEvent>(_onSkipPrevious);
    on<PauseTrack>((event, emit) => player.pause());
    on<ResumeTrack>((event, emit) => player.play());
    on<StopPlaybackEvent>((event, emit) async {
      _requestId++;
      _prepared = null;
      emit(const AudioPlayerState());
      await player.stop();
    });
    on<SeekTrackEvent>((event, emit) => player.seek(event.position));
    on<TriggerAiShuffleEvent>((event, emit) => _playSuggestions(emit));
    on<SaveTrackToLibraryEvent>(_onSaveToLibrary);
    on<UpdateTrackLikedStatus>((event, emit) {
      if (state.currentTrack?.id == event.trackId) {
        emit(state.copyWith(currentTrack: state.currentTrack!.copyWith(isLiked: event.isLiked)));
      }
    });

    on<_UpdatePosition>((event, emit) {
      emit(state.copyWith(position: event.position));
      _prepareNext();
    });
    on<_UpdateDuration>((event, emit) => emit(state.copyWith(duration: event.duration)));
    on<_UpdatePlaying>((event, emit) {
      emit(state.copyWith(isPlaying: event.isPlaying));
      _setLocks(event.isPlaying);
    });
    on<_TrackCompleted>((event, emit) async {
      if (event.requestId != _requestId) return; // The user has just skipped it.
      final next = state.queue.next();
      if (next != null) {
        await _start(next, emit);
      } else {
        player.waitForNext();
        await _playSuggestions(emit, afterEnd: true);
      }
    });
    on<_PlaybackFailed>(_onPlaybackFailed);

    _subscriptions.addAll([
      player.positionStream.listen((position) => add(_UpdatePosition(position))),
      player.durationStream.listen((duration) {
        if (duration != null) add(_UpdateDuration(duration));
      }),
      player.playingStream.listen((playing) => add(_UpdatePlaying(playing))),
      player.completedStream.listen((_) => add(_TrackCompleted(_requestId))),
      player.errorStream.listen((error) => add(_PlaybackFailed(error))),
    ]);
    player.onSkipToNext = () async => add(SkipNextEvent());
    player.onSkipToPrevious = () async => add(SkipPreviousEvent());
  }

  /// Play the current track of [queue]. Tracks that fail are skipped, up to a limit, so that a lost
  /// connection does not run through the whole playlist.
  Future<void> _start(
    PlayQueue queue,
    Emitter<AudioPlayerState> emit, {
    Duration position = Duration.zero,
    bool isRetry = false,
  }) async {
    final requestId = ++_requestId;
    _retried = isRetry;
    emit(state.copyWith(clearError: true));

    PlayQueue? candidate = queue;
    for (var failures = 0; candidate != null; candidate = state.queue.next()) {
      final track = candidate.current!;
      player.announce(track);
      emit(
        state.copyWith(
          queue: candidate,
          currentTrack: track,
          position: position,
          duration: Duration(seconds: track.duration ?? 0),
        ),
      );
      try {
        final localPath = isRetry ? null : await downloads.localPath(track);
        final source = localPath != null ? Uri.file(localPath) : await _streamLink(track);
        if (requestId != _requestId) return;
        await player.load(source, position: position);
        if (requestId != _requestId) return;
        _loadedId = requestId;
        if (localPath != null) {
          emit(state.copyWith(currentTrack: state.currentTrack!.copyWith(localPath: localPath)));
        }
        if (!isRetry) unawaited(_reportPlay(track));
        return;
      } catch (e) {
        if (requestId != _requestId) return;
        _log('cannot play ${track.id}: $e');
        emit(state.copyWith(errorMessage: 'Could not play "${track.title}": ${_describe(e)}'));
        if (++failures >= _maxFailuresInARow) break;
        position = Duration.zero;
      }
    }
    await player.abandon();
  }

  Future<Uri> _streamLink(Track track) async {
    final prepared = _prepared;
    _prepared = null;
    if (prepared != null && prepared.isFor(track)) return prepared.uri;
    return trackRepository.getStreamUrl(track.remoteId ?? track.id);
  }

  /// Request the next link early, so that there is no pause between two tracks.
  Future<void> _prepareNext() async {
    final next = state.queue.upcoming;
    final remaining = state.duration - state.position;
    if (next == null || _preparing || state.duration == Duration.zero || remaining > _prepareBeforeEnd) return;
    if (_prepared?.isFor(next) ?? false) return;
    _preparing = true;
    try {
      _prepared = _PreparedLink(next.id, await trackRepository.getStreamUrl(next.remoteId ?? next.id));
    } catch (e) {
      _log('preparing the next track failed: $e'); // It is requested again when the track starts.
      await Future<void>.delayed(const Duration(seconds: 5));
    } finally {
      _preparing = false;
    }
  }

  /// Count the play, and let the server download the track that comes next.
  Future<void> _reportPlay(Track track) async {
    final next = state.queue.upcoming;
    try {
      await trackRepository.playTrack(track.id);
      if (next?.remoteId != null) await trackRepository.prefetch(next!.remoteId!);
    } catch (e) {
      _log('reporting a play failed: $e');
    }
  }

  Future<void> _onAddToQueue(AddToQueueEvent event, Emitter<AudioPlayerState> emit) async {
    if (state.queue.current == null) {
      await _start(PlayQueue([event.track]), emit);
      return;
    }
    emit(state.copyWith(queue: state.queue.add(event.track, playNext: event.playNext)));
  }

  Future<void> _onSkipPrevious(SkipPreviousEvent event, Emitter<AudioPlayerState> emit) async {
    final previous = state.queue.previous();
    if (previous == null || state.position > _restartAfter) {
      await player.seek(Duration.zero);
    } else {
      await _start(previous, emit);
    }
  }

  /// Playback broke off, for example because the link expired during a long pause.
  Future<void> _onPlaybackFailed(_PlaybackFailed event, Emitter<AudioPlayerState> emit) async {
    // Errors while loading are handled in _start.
    if (_loadedId != _requestId || state.queue.current == null) return;
    _log('playback error: ${event.error}');
    if (!_retried) {
      await _start(state.queue, emit, position: state.position, isRetry: true);
      return;
    }
    final message = 'Could not play "${state.currentTrack!.title}"';
    final next = state.queue.next();
    if (next != null) {
      await _start(next, emit);
    } else {
      await player.abandon();
    }
    emit(state.copyWith(errorMessage: message));
  }

  /// Play what the AI suggests. After the end of a queue, [afterEnd] ends the session on failure.
  Future<void> _playSuggestions(Emitter<AudioPlayerState> emit, {bool afterEnd = false}) async {
    if (state.isAiShuffling) return;
    final requestId = _requestId;
    emit(state.copyWith(isAiShuffling: true, clearError: true));
    String? error;
    var suggestions = <Track>[];
    try {
      if (await trackRepository.apiClient.getToken() == null) {
        error = 'Log in to use AI Shuffle';
      } else {
        final context = {
          for (final track in [?state.currentTrack, ...state.queue.tracks]) track.remoteId ?? track.id,
        };
        suggestions = await trackRepository.getAiShuffle(context.toList());
        if (suggestions.isEmpty) error = 'AI Shuffle found no tracks';
      }
    } catch (e) {
      _log('AI shuffle failed: $e');
      error = 'AI Shuffle failed: ${_describe(e)}';
    }
    emit(state.copyWith(isAiShuffling: false, errorMessage: error));
    if (requestId != _requestId) return; // The user started something else meanwhile.
    if (suggestions.isNotEmpty) {
      await _start(PlayQueue(suggestions), emit);
    } else if (afterEnd) {
      await player.abandon();
    }
  }

  Future<void> _onSaveToLibrary(SaveTrackToLibraryEvent event, Emitter<AudioPlayerState> emit) async {
    if (state.isSavingToLibrary) return;
    final track = event.track;
    emit(state.copyWith(isSavingToLibrary: true, clearError: true));
    try {
      await trackRepository.saveToLibrary(track.id);
      final source = await trackRepository.getStreamUrl(track.remoteId ?? track.id);
      final path = await downloads.download(track, source);
      if (state.currentTrack?.id == track.id) {
        emit(state.copyWith(currentTrack: state.currentTrack!.copyWith(localPath: path)));
      }
      emit(state.copyWith(isSavingToLibrary: false));
    } catch (e) {
      _log('save to library failed: $e');
      emit(state.copyWith(isSavingToLibrary: false, errorMessage: 'Could not save the track: ${_describe(e)}'));
    }
  }

  static String _describe(Object error) => error is ApiException ? error.message : 'connection problem';

  Future<void> _setLocks(bool acquire) async {
    try {
      await _lockChannel.invokeMethod<void>(acquire ? 'acquireLocks' : 'releaseLocks');
    } on MissingPluginException {
      // Only Android needs these locks.
    } on PlatformException catch (e) {
      _log('wake locks: $e');
    }
  }

  static void _log(String message) => debugPrint('HUMSHELF_PLAYER: $message');

  @override
  Future<void> close() async {
    for (final subscription in _subscriptions) {
      await subscription.cancel();
    }
    await _setLocks(false);
    return super.close();
  }
}
