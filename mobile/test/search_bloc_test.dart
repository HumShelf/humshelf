import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:humshelf/logic/blocs/search_bloc.dart';
import 'package:humshelf/models/track.dart';

import 'fakes.dart';

class _SlowSearch extends FakeRepository {
  final requests = <String, Completer<List<Track>>>{};

  @override
  Future<List<Track>> searchTracks(String query, {int offset = 0, int limit = 20}) =>
      (requests[query] = Completer()).future;
}

void main() {
  test('late results of an earlier search are ignored', () async {
    final repository = _SlowSearch();
    final bloc = SearchBloc(trackRepository: repository);
    addTearDown(bloc.close);
    bloc
      ..add(SearchQueryChanged('b'))
      ..add(SearchQueryChanged('bj'));
    await pumpEventQueue();
    repository.requests['bj']!.complete([track('new')]);
    await pumpEventQueue();
    repository.requests['b']!.complete([track('old')]);
    await pumpEventQueue();
    expect((bloc.state as SearchSuccess).tracks.single.id, 'new');

    bloc.add(SearchQueryChanged('x'));
    await pumpEventQueue();
    bloc.add(SearchQueryChanged(''));
    repository.requests['x']!.completeError(Exception('late'));
    await pumpEventQueue();
    expect(bloc.state, isA<SearchInitial>());
  });
}
