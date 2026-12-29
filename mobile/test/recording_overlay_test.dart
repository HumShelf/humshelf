import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:humshelf/repositories/track_repository.dart';
import 'package:humshelf/ui/widgets/recording_overlay.dart';
import 'package:material_ui/material_ui.dart';
import 'package:record/record.dart';

/// Notes what it is asked to do. Finished recordings are in [file].
class _FakeRecorder implements AudioRecorder {
  _FakeRecorder(this.file);

  final File file;
  final calls = <String>[];

  @override
  Future<bool> hasPermission({bool request = true}) async => true;
  @override
  Future<void> start(RecordConfig config, {required String path}) async => calls.add('start');
  @override
  Future<String?> stop() async {
    calls.add('stop');
    return file.path;
  }

  @override
  Future<void> cancel() async => calls.add('cancel');
  @override
  Future<void> dispose() async => calls.add('dispose');
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _FakeRepository implements TrackRepository {
  final received = <Uint8List>[];

  @override
  Future<Map<String, dynamic>> identifyMelody(Uint8List audioBytes) async {
    received.add(audioBytes);
    return {'title': 'Found'};
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  late Directory folder;
  late _FakeRecorder recorder;
  late _FakeRepository repository;

  setUp(() {
    folder = Directory.systemTemp.createTempSync('humshelf-test-');
    recorder = _FakeRecorder(File('${folder.path}/hum.m4a')..writeAsBytesSync([1, 2, 3]));
    repository = _FakeRepository();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('plugins.flutter.io/path_provider'),
      (_) async => folder.path,
    );
  });
  tearDown(() => folder.deleteSync(recursive: true));

  Future<List<String>> open(WidgetTester tester) async {
    final titles = <String>[];
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () => showDialog<void>(
            context: context,
            builder: (_) => RecordingOverlay(
              repository: repository,
              onSuccess: (result) => titles.add(result['title'] as String),
              onError: (message) => fail(message),
              recorder: recorder,
            ),
          ),
          child: const Text('Hum'),
        ),
      ),
    ));
    await tester.tap(find.text('Hum'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    return titles;
  }

  testWidgets('Cancel deletes the recording', (tester) async {
    await open(tester);
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(recorder.calls, ['start', 'cancel', 'dispose']);
    expect(repository.received, isEmpty);
  });

  testWidgets('A tap beside the window deletes the recording too', (tester) async {
    await open(tester);
    await tester.tapAt(const Offset(5, 5));
    await tester.pumpAndSettle();
    expect(recorder.calls, ['start', 'cancel', 'dispose']);
  });

  testWidgets('A finished recording is sent and then deleted', (tester) async {
    final titles = await open(tester);
    await tester.pump(const Duration(seconds: 9));
    // Files are read in real time, everything else in simulated time.
    for (var turn = 0; turn < 100 && titles.isEmpty; turn++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 10)));
      await tester.pump();
    }
    await tester.pumpAndSettle();
    expect(titles, ['Found']);
    expect(repository.received.single, [1, 2, 3]);
    expect(recorder.file.existsSync(), isFalse);
    expect(recorder.calls, ['start', 'stop', 'dispose']);
  });
}
