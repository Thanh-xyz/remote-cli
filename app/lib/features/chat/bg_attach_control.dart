import 'package:flutter/cupertino.dart';
import 'package:flutter/material.dart';

import '../../core/bridge/models.dart';

bool shouldOfferBgAttach({
  required bool supported,
  required String? liveKind,
  required bool terminalSynced,
  required bool? injectable,
}) => supported && liveKind == 'bg' && terminalSynced && injectable != true;

class BgAttachControl extends StatefulWidget {
  const BgAttachControl({
    super.key,
    required this.attach,
    this.background = true,
  });

  final Future<Map<String, dynamic>> Function() attach;
  final bool background;

  @override
  State<BgAttachControl> createState() => _BgAttachControlState();
}

class _BgAttachControlState extends State<BgAttachControl> {
  bool _busy = false;
  bool _attached = false;

  Future<void> _run() async {
    setState(() => _busy = true);
    final attached = await confirmAttachControl(
      context,
      attach: widget.attach,
      background: widget.background,
    );
    if (!mounted) return;
    setState(() {
      _busy = false;
      _attached = attached && widget.background;
    });
  }

  @override
  Widget build(BuildContext context) {
    final label = _attached
        ? 'Đã gắn'
        : _busy
        ? 'Đang gắn…'
        : 'Gắn điều khiển';
    return CupertinoButton(
      key: _attached
          ? const ValueKey('bg-attached-label')
          : const ValueKey('bg-attach-button'),
      padding: const EdgeInsets.symmetric(horizontal: 3),
      minimumSize: const Size(44, 44),
      onPressed: _busy || _attached ? null : _run,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          color: CupertinoColors.activeBlue.withValues(alpha: .12),
          borderRadius: BorderRadius.circular(14),
        ),
        child: Text(label, style: const TextStyle(fontSize: 13)),
      ),
    );
  }
}

Future<bool> confirmAttachControl(
  BuildContext context, {
  required Future<Map<String, dynamic>> Function() attach,
  bool background = false,
}) async {
  final confirmed = await showCupertinoDialog<bool>(
    context: context,
    builder: (context) => CupertinoAlertDialog(
      title: const Text('Gắn điều khiển?'),
      content: Text(
        background
            ? 'App sẽ mở thêm một tiến trình để điều khiển phiên nền này.'
            : 'Cho phép app điều khiển phiên đang chọn.',
      ),
      actions: [
        CupertinoDialogAction(
          onPressed: () => Navigator.of(context).pop(false),
          child: const Text('Huỷ'),
        ),
        CupertinoDialogAction(
          isDefaultAction: true,
          onPressed: () => Navigator.of(context).pop(true),
          child: const Text('Gắn'),
        ),
      ],
    ),
  );
  if (confirmed != true || !context.mounted) return false;

  var attached = false;
  String message;
  try {
    attached = (await attach())['attached'] == true;
    message = attached
        ? 'Đã gắn điều khiển phiên.'
        : 'Không gắn được điều khiển. Hãy thử lại.';
  } catch (error) {
    message = switch (error) {
      RcBridgeException(code: 'terminal_busy' || 'session_active') =>
        'Phiên này đang do terminal điều khiển.',
      RcBridgeException(code: 'terminal_owner_unknown') => 'Có Codex chạy cùng thư mục. Chưa xác minh được terminal đang giữ phiên nào.',
      RcBridgeException(code: 'session_busy') =>
        'Phiên đang chạy. Hãy chờ lượt kết thúc.',
      _ => 'Không gắn được điều khiển. Hãy thử lại.',
    };
  }
  if (context.mounted) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }
  return attached;
}
