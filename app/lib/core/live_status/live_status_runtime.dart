import 'dart:async';

import 'package:flutter/widgets.dart' hide ConnectionState;
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../features/lanes/lane_state.dart';
import '../../features/lanes/lanes_controller.dart';
import '../../features/settings/settings_controller.dart';
import '../background/background_keeper.dart';
import '../connection/connection_manager.dart';
import 'live_status_channel.dart';
import 'live_status_controller.dart';
import 'live_status_summary.dart';

class _LiveStatusLifecycleObserver with WidgetsBindingObserver {
  _LiveStatusLifecycleObserver(this._onBackgroundChanged);

  final void Function(bool inBackground) _onBackgroundChanged;

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.inactive ||
        state == AppLifecycleState.hidden) {
      _onBackgroundChanged(true);
    } else if (state == AppLifecycleState.resumed) {
      _onBackgroundChanged(false);
    }
  }
}

/// Keeps iOS Live Activity & Android foreground notification synchronized with
/// all connected servers' lanes and user settings.
final liveStatusRuntimeProvider = Provider<void>((ref) {
  final keeper = ref.read(backgroundKeeperProvider);
  final controller = LiveStatusController(
    channel: ref.read(liveActivityChannelProvider),
    androidUpdater: ({required title, required text, deepLink}) =>
        keeper.updateLiveStatusNotification(title: title, text: text),
  );

  final observer = _LiveStatusLifecycleObserver(
    (inBackground) =>
        unawaited(controller.onAppLifecycleChanged(inBackground: inBackground)),
  );
  WidgetsBinding.instance.addObserver(observer);
  unawaited(controller.reconcileOnLaunch());

  final laneSubs = <String, ProviderSubscription<LaneState>>{};

  void recompute() {
    final settings = ref.read(settingsControllerProvider).asData?.value;
    final mode = settings?.liveActivityMode ?? LiveActivityMode.auto;
    final hideTitles = settings?.hideLiveActivityTitles ?? false;
    unawaited(controller.setMode(mode));

    final connections = ref.read(connectionManagerProvider);
    final statusMap = <String, ConnectionStatus>{
      for (final entry in connections.entries) entry.key: entry.value.status,
    };
    final serverLanes = <String, Iterable<Lane>>{};
    for (final serverId in connections.keys) {
      serverLanes[serverId] = ref
          .read(lanesControllerProvider(serverId))
          .lanes
          .values;
    }
    final summary = LiveStatusSummary.from(
      connections: statusMap,
      serverLanes: serverLanes,
      hideTitlesOnLockScreen: hideTitles,
    );
    unawaited(controller.onSummaryChanged(summary));
  }

  void syncSubscriptions(Map<String, ConnectionState> connections) {
    for (final removed in laneSubs.keys.toList()) {
      if (!connections.containsKey(removed)) {
        laneSubs.remove(removed)?.close();
      }
    }
    for (final serverId in connections.keys) {
      laneSubs.putIfAbsent(
        serverId,
        () => ref.listen<LaneState>(
          lanesControllerProvider(serverId),
          (_, _) => recompute(),
        ),
      );
    }
    recompute();
  }

  ref.listen<Map<String, ConnectionState>>(
    connectionManagerProvider,
    (_, next) => syncSubscriptions(next),
    fireImmediately: true,
  );
  ref.listen(
    settingsControllerProvider,
    (_, _) => recompute(),
  );

  ref.onDispose(() {
    WidgetsBinding.instance.removeObserver(observer);
    for (final sub in laneSubs.values) {
      sub.close();
    }
    laneSubs.clear();
    unawaited(controller.dispose());
  });
});
