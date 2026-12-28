class Track {
  final String id;
  final String title;
  final String? artist;
  final String? album;
  final String sourceType;
  final String? remoteId;

  /// File of a downloaded track on this device. Never comes from the server.
  final String? localPath;
  final bool isCached;
  final int? duration;
  final String? thumbnail;
  final bool isLiked;

  Track({
    required this.id,
    required this.title,
    this.artist,
    this.album,
    required this.sourceType,
    this.remoteId,
    this.localPath,
    this.isCached = false,
    this.duration,
    this.thumbnail,
    this.isLiked = false,
  });

  /// Read a track from the API. Covers of the user's own files have an address relative to [server].
  factory Track.fromJson(Map<String, dynamic> json, {String server = ''}) {
    final String? thumbnail = json['thumbnail'];
    return Track(
      id: json['id'] ?? '',
      title: json['title'] ?? 'Unknown',
      artist: json['artist'],
      album: json['album'],
      sourceType: json['source_type'] ?? 'local',
      remoteId: json['remote_id'],
      isCached: json['is_cached'] ?? false,
      duration: json['duration'],
      thumbnail: thumbnail == null ? null : Uri.tryParse(server)?.resolve(thumbnail).toString(),
      isLiked: json['is_liked'] ?? false,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'title': title,
      'artist': artist,
      'album': album,
      'source_type': sourceType,
      'remote_id': remoteId,
      'is_cached': isCached,
      'duration': duration,
      'thumbnail': thumbnail,
      'is_liked': isLiked,
    };
  }

  Track copyWith({
    String? id,
    String? title,
    String? artist,
    String? album,
    String? sourceType,
    String? remoteId,
    String? localPath,
    bool? isCached,
    int? duration,
    String? thumbnail,
    bool? isLiked,
  }) {
    return Track(
      id: id ?? this.id,
      title: title ?? this.title,
      artist: artist ?? this.artist,
      album: album ?? this.album,
      sourceType: sourceType ?? this.sourceType,
      remoteId: remoteId ?? this.remoteId,
      localPath: localPath ?? this.localPath,
      isCached: isCached ?? this.isCached,
      duration: duration ?? this.duration,
      thumbnail: thumbnail ?? this.thumbnail,
      isLiked: isLiked ?? this.isLiked,
    );
  }
}
