import '../models/track.dart';

/// The tracks to play and the position in them. Every change returns a new queue.
class PlayQueue {
  final List<Track> tracks;
  final int index;

  const PlayQueue.empty() : tracks = const [], index = 0;

  PlayQueue(List<Track> tracks, {int index = 0})
    : assert(tracks.isEmpty || (index >= 0 && index < tracks.length)),
      tracks = List.unmodifiable(tracks),
      index = tracks.isEmpty ? 0 : index;

  Track? get current => tracks.isEmpty ? null : tracks[index];

  Track? get upcoming => index + 1 < tracks.length ? tracks[index + 1] : null;

  /// The queue moved to the next track, or null at the end.
  PlayQueue? next() => upcoming == null ? null : PlayQueue(tracks, index: index + 1);

  /// The queue moved to the previous track, or null at the start.
  PlayQueue? previous() => index == 0 ? null : PlayQueue(tracks, index: index - 1);

  /// Add a track at the end, or directly after the current one.
  PlayQueue add(Track track, {bool playNext = false}) {
    final position = playNext && tracks.isNotEmpty ? index + 1 : tracks.length;
    return PlayQueue([...tracks]..insert(position, track), index: index);
  }
}
