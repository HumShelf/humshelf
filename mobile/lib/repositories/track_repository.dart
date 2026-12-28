import 'dart:convert';
import 'dart:typed_data';
import '../models/track.dart';
import 'api_client.dart';

class TrackRepository {
  final ApiClient apiClient;

  TrackRepository({required this.apiClient});

  Future<List<Track>> searchTracks(
    String query, {
    int offset = 0,
    int limit = 20,
  }) async {
    final response = await apiClient.get(
      '/tracks/search?q=${Uri.encodeQueryComponent(query)}&offset=$offset&limit=$limit',
    );

    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => Track.fromJson(json, server: apiClient.baseUrl)).toList();
    }
    return [];
  }

  /// Signed stream URL from POST /tracks/stream/grant (short-lived).
  Future<Uri> getStreamUrl(String trackId) async {
    final response = await apiClient.post(
      '/tracks/stream/grant',
      body: {'track_id': trackId},
    );
    if (response.statusCode == 401) {
      throw const ApiException('Your session has expired, please log in again', statusCode: 401);
    }
    if (response.statusCode != 200) {
      throw ApiException.fromResponse(response, 'The server refused the track');
    }
    final data = jsonDecode(response.body) as Map<String, dynamic>;
    final url = Uri.tryParse(data['stream_url'] as String? ?? '');
    if (url == null || !ApiClient.isSafeUrl(url)) {
      throw const ApiException('The server returned an invalid stream address');
    }
    return url;
  }

  /// Let the server download a track that will probably be played next.
  Future<void> prefetch(String trackId) async {
    await apiClient.post('/tracks/$trackId/prefetch');
  }

  Future<void> likeTrack(String trackId, {bool isLiked = true}) async {
    await apiClient.post('/tracks/$trackId/like?is_liked=$isLiked');
  }

  Future<void> playTrack(String trackId) async {
    await apiClient.post('/tracks/$trackId/play');
  }

  Future<List<Track>> getLikedTracks() async {
    final response = await apiClient.get('/tracks/liked');
    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => Track.fromJson(json, server: apiClient.baseUrl)).toList();
    }
    throw ApiException.fromResponse(response, 'Could not load your liked songs');
  }

  Future<List<Map<String, dynamic>>> getPlaylists() async {
    final response = await apiClient.get('/playlists');
    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.cast<Map<String, dynamic>>();
    }
    throw ApiException.fromResponse(response, 'Could not load your playlists');
  }

  Future<List<Track>> getPlaylistTracks(String playlistId) async {
    final response = await apiClient.get('/playlists/$playlistId/tracks');
    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => Track.fromJson(json, server: apiClient.baseUrl)).toList();
    }
    throw ApiException.fromResponse(response, 'Could not load the playlist');
  }

  Future<bool> addToPlaylist(String playlistId, String trackId) async {
    final response = await apiClient.post(
      '/playlists/$playlistId/tracks',
      body: {'track_id': trackId},
      useFormData: true,
    );
    return response.statusCode == 200;
  }

  Future<bool> createPlaylist(String name) async {
    final response = await apiClient.post(
      '/playlists',
      body: {'name': name},
      useFormData: true,
    );
    return response.statusCode == 200 || response.statusCode == 201;
  }

  Future<bool> removeFromPlaylist(String playlistId, String trackId) async {
    final response = await apiClient.delete(
      '/playlists/$playlistId/tracks/$trackId',
    );
    return response.statusCode == 200;
  }

  Future<bool> deletePlaylist(String playlistId) async {
    final response = await apiClient.delete('/playlists/$playlistId');
    return response.statusCode == 200;
  }

  Future<Map<String, dynamic>> getStorageInfo() async {
    final response = await apiClient.get('/system/storage');
    if (response.statusCode == 200) {
      return jsonDecode(response.body);
    }
    return {};
  }

  /// Save a YouTube track permanently to the server's library.
  Future<void> saveToLibrary(String trackId) async {
    final response = await apiClient.post('/tracks/$trackId/save-to-library');
    if (response.statusCode != 200) {
      throw ApiException.fromResponse(response, 'The server could not save the track');
    }
  }

  /// Sends recorded audio to the backend for Gemini melody identification.
  /// Returns {artist, title, confidence, remote_id, thumbnail} on success.
  /// Throws an [ApiException] on failure.
  Future<Map<String, dynamic>> identifyMelody(Uint8List audioBytes) async {
    final response = await apiClient.postMultipart(
      '/ai/identify',
      fileField: 'audio',
      fileBytes: audioBytes,
      filename: 'hum.m4a',
      mimeType: 'audio/mp4',
      timeout: const Duration(seconds: 60),
    );

    if (response.statusCode != 200) {
      throw ApiException.fromResponse(response, 'Could not identify the melody');
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  /// Fetches AI-suggested tracks from Groq based on the provided context track IDs.
  Future<List<Track>> getAiShuffle(List<String> trackIds) async {
    final response = await apiClient.post(
      '/tracks/ai-shuffle',
      body: {'track_ids': trackIds},
      timeout: const Duration(seconds: 60),
    );
    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => Track.fromJson(json, server: apiClient.baseUrl)).toList();
    }
    throw ApiException.fromResponse(response, 'no suggestions available');
  }
}
