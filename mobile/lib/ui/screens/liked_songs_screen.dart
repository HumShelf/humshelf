import 'package:material_ui/material_ui.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../models/track.dart';
import '../../repositories/api_client.dart';
import '../../repositories/track_repository.dart';
import '../../logic/blocs/audio_player_bloc.dart';
import '../widgets/load_error.dart';

class LikedSongsScreen extends StatefulWidget {
  const LikedSongsScreen({super.key});

  @override
  State<LikedSongsScreen> createState() => _LikedSongsScreenState();
}

class _LikedSongsScreenState extends State<LikedSongsScreen> {
  List<Track> _tracks = [];
  bool _isLoading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadLikedTracks();
  }

  Future<void> _loadLikedTracks() async {
    final repository = context.read<TrackRepository>();
    setState(() {
      _isLoading = _isLoading || _error != null;
      _error = null;
    });
    try {
      final tracks = await repository.getLikedTracks();
      if (mounted) setState(() => _tracks = tracks);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Liked Songs'),
        actions: [
          if (_tracks.isNotEmpty) ...[
            IconButton(
              icon: const Icon(Icons.shuffle),
              tooltip: 'Shuffle',
              onPressed: () {
                final shuffledTracks = List<Track>.from(_tracks)..shuffle();
                context.read<AudioPlayerBloc>().add(
                  PlayPlaylistEvent(shuffledTracks),
                );
              },
            ),
            IconButton(
              icon: const Icon(Icons.play_circle_fill),
              tooltip: 'Play All',
              onPressed: () {
                context.read<AudioPlayerBloc>().add(PlayPlaylistEvent(_tracks));
              },
            ),
          ],
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
          ? LoadError(message: _error!, onRetry: _loadLikedTracks)
          : _tracks.isEmpty
          ? const Center(child: Text('No liked songs yet!'))
          : ListView.builder(
              padding: const EdgeInsets.only(bottom: 20),
              itemCount: _tracks.length,
              itemBuilder: (context, index) {
                final track = _tracks[index];
                return ListTile(
                  leading: track.thumbnail != null
                      ? ClipRRect(
                          borderRadius: BorderRadius.circular(4),
                          child: Image.network(
                            track.thumbnail!,
                            width: 50,
                            height: 50,
                            fit: BoxFit.cover,
                          ),
                        )
                      : const Icon(Icons.music_note),
                  title: Text(track.title),
                  subtitle: Text(track.artist ?? 'Unknown Artist'),
                  trailing: IconButton(
                    icon: const Icon(Icons.favorite, color: Colors.red),
                    onPressed: () async {
                      await context.read<TrackRepository>().likeTrack(
                        track.id,
                        isLiked: false,
                      );
                      _loadLikedTracks();
                    },
                  ),
                  onTap: () {
                    context.read<AudioPlayerBloc>().add(PlayTrackEvent(track));
                  },
                );
              },
            ),
    );
  }
}
