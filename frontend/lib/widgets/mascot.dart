import 'dart:math' as math;

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:lottie/lottie.dart';

/// Ko Toe Pwar (ကိုတိုးပွား), the app's mascot: a baby elephant in Myanmar
/// dress. Only these poses ship with the app (assets/mascot/); none of them
/// has text in it, so no extra fonts are needed.
enum MascotPose {
  /// Round head-and-shoulders avatar on a mint circle: the chat's face.
  face('face'),
  aibuddyHappy('aibuddy_happy'),
  quickaddJoy('quickadd_joy'),
  budgetpieHappy('budgetpie_happy'),
  goalJoy('goal_joy'),
  mailHappy('mail_happy'),
  ideaHappy('idea_happy'),
  offlineSad('offline_sad'),
  oopsSad('oops_sad'),
  trophyJoy('trophy_joy');

  const MascotPose(this.fileName);

  final String fileName;

  String get asset => 'assets/mascot/$fileName.svg';

  /// Full-body poses are drawn on a 400 × 500 canvas; the face is round.
  double get aspectRatio => this == face ? 1 : 400 / 500;

  /// The pose for a full-page error: [offlineSad] when [message] says the
  /// server couldn't be reached (no connection, timeout), [oopsSad] for
  /// anything else.
  static MascotPose forError(String? message) =>
      isConnectionErrorMessage(message) ? offlineSad : oopsSad;
}

/// True when [message] is one of the app's "can't reach the server" errors
/// (see ApiService.networkErrorMessage / timeoutMessage, in either language)
/// or a raw socket / browser fetch failure.
bool isConnectionErrorMessage(String? message) {
  if (message == null || message.trim().isEmpty) return false;
  for (final lang in const ['en', 'my']) {
    final l = AppLocalizations(Locale(lang));
    if (message.contains(l.errorNetworkUnreachable) || message.contains(l.errorRequestTimedOut)) {
      return true;
    }
  }
  return RegExp(
    r'SocketException|Failed host lookup|XMLHttpRequest error|Connection (refused|reset|closed)|Network is unreachable',
    caseSensitive: false,
  ).hasMatch(message);
}

/// Ko Toe Pwar moving (assets/mascot/motions/, Lottie files on the same
/// 400 × 500 canvas as the poses).
enum MascotMotion {
  mingalaba(restAt: 0.7),
  wave,
  thinking,
  nod,
  search,
  scan,
  like,
  earflap,
  checklist,
  calculate,
  idea(restAt: 0.7),
  chart(restAt: 0.8),
  laptop(restAt: 0.8),
  celebrate,
  shrug,
  oops(restAt: 0.55),
  sleepy(restAt: 0.6),
  reminder,
  quickadd,
  trophy;

  const MascotMotion({this.restAt = 1});

  /// Where he stands still, 0 to 1: at the end of a motion that plays once,
  /// in the pause of one that repeats, and always when animations are off.
  /// Not the last frame where what he shows (the light bulb, the speech
  /// bubble, the finished chart) is already gone by then.
  final double restAt;

  String get asset => 'assets/mascot/motions/$name.json';

  /// The pause in every round of a motion that repeats: a long wait would be
  /// tiring to look at without it.
  static const pause = Duration(milliseconds: 900);

  /// How far into the motion he is, [round] (0 to 1) into one round of
  /// playing it for [length] with the [pause] in it.
  double progressAt(double round, Duration length) {
    final play = length.inMicroseconds;
    final at = round * (play + pause.inMicroseconds);
    final rest = play * restAt;
    if (at <= rest) return at / play;
    if (at <= rest + pause.inMicroseconds) return restAt;
    return math.min(1, (at - pause.inMicroseconds) / play);
  }
}

/// Loads how he looks without a connection. On the web every picture comes
/// over the network when it is first shown: too late once it is gone.
Future<void> loadOfflineMascot({bool onWeb = kIsWeb}) async {
  if (!onWeb) return;
  for (final motion in const [MascotMotion.shrug, MascotMotion.oops]) {
    try {
      await AssetLottie(motion.asset).load();
    } catch (_) {
      // Only a picture; the page's words say what is wrong.
    }
  }
}

/// [size] made smaller where there is little room: a short screen, the
/// keyboard open, or large text.
double mascotSizeFor(BuildContext context, double size) {
  final view = View.of(context);
  final height = MediaQuery.sizeOf(context).height - view.viewInsets.bottom / view.devicePixelRatio;
  final text = MediaQuery.textScalerOf(context).scale(14) / 14;
  return size * (height / 760).clamp(0.5, 1.0) / text.clamp(1.0, 1.6);
}

/// Ko Toe Pwar in one of his [MascotPose]s, or moving when a [motion] is
/// given. [size] is his height (the face's diameter); the width follows the
/// pose.
///
/// A motion plays once and stops; with [loop] (only for a wait) it repeats
/// with a short pause. The [pose] is what shows if the motion can't load.
/// With animations off on the phone he stands still.
///
/// Decorative by default (screen readers skip him): pass [semanticLabel] only
/// where he stands for something, such as the chat's top bar.
class Mascot extends StatelessWidget {
  const Mascot(this.pose, {super.key, this.size = 120, this.semanticLabel, this.motion, this.loop = false});

  /// His round face, e.g. next to a chat reply.
  const Mascot.face({super.key, this.size = 28, this.semanticLabel})
      : pose = MascotPose.face,
        motion = null,
        loop = false;

  /// His round face, nodding while he answers.
  const Mascot.talkingFace({super.key, this.size = 36, this.semanticLabel})
      : pose = MascotPose.face,
        motion = MascotMotion.nod,
        loop = true;

  final MascotPose pose;
  final double size;
  final String? semanticLabel;
  final MascotMotion? motion;
  final bool loop;

  @override
  Widget build(BuildContext context) {
    final width = size * pose.aspectRatio;
    final still = SvgPicture.asset(
      pose.asset,
      width: width,
      height: size,
      fit: BoxFit.contain,
      excludeFromSemantics: semanticLabel == null,
      semanticsLabel: semanticLabel,
    );
    final motion = this.motion;
    // The box is the same before and after the file loads: nothing jumps.
    return SizedBox(
      width: width,
      height: size,
      child: motion == null
          ? still
          : _Moving(
              key: ValueKey(motion),
              motion: motion,
              loop: loop,
              still: still,
              semanticLabel: semanticLabel,
              face: pose == MascotPose.face ? size : null,
            ),
    );
  }
}

class _Moving extends StatefulWidget {
  const _Moving({
    super.key,
    required this.motion,
    required this.loop,
    required this.still,
    required this.semanticLabel,
    required this.face,
  });

  final MascotMotion motion;
  final bool loop;
  final Widget still;
  final String? semanticLabel;

  /// The diameter of his round face; null for his whole body.
  final double? face;

  @override
  State<_Moving> createState() => _MovingState();
}

class _MovingState extends State<_Moving> with SingleTickerProviderStateMixin {
  late final AnimationController _controller = AnimationController(vsync: this);
  LottieComposition? _composition;
  bool _failed = false;
  bool? _off;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final LottieComposition composition;
    try {
      composition = await AssetLottie(widget.motion.asset).load();
    } catch (_) {
      if (mounted) setState(() => _failed = true);
      return;
    }
    if (!mounted) return;
    setState(() => _composition = composition);
    _play();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final off = MediaQuery.disableAnimationsOf(context);
    if (off == _off) return;
    _off = off;
    _play();
  }

  @override
  void didUpdateWidget(_Moving old) {
    super.didUpdateWidget(old);
    if (old.loop != widget.loop) _play();
  }

  void _play() {
    final length = _composition?.duration;
    // A motion shown before is in memory: it is here before the page has said
    // whether animations are off (then didChangeDependencies plays it).
    if (length == null || _off == null) return;
    if (_off!) {
      _controller.stop();
    } else if (widget.loop) {
      _controller.duration = length + MascotMotion.pause;
      _controller.repeat();
    } else {
      _controller.duration = length * widget.motion.restAt;
      _controller.forward();
    }
  }

  double _progress(double value) {
    if (_off!) return widget.motion.restAt;
    return widget.loop
        ? widget.motion.progressAt(value, _composition!.duration)
        : value * widget.motion.restAt;
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_failed) return widget.still;
    final composition = _composition;
    // His still face is the same picture; a whole pose is another one, and
    // would jump into the motion.
    if (composition == null) return widget.face != null ? widget.still : const SizedBox.shrink();
    Widget moving = Lottie(
      composition: composition,
      controller: _controller.drive(Animatable.fromCallback(_progress)),
      fit: BoxFit.fill,
    );
    final face = widget.face;
    if (face != null) moving = _round(moving, face);
    final label = widget.semanticLabel;
    return label == null ? ExcludeSemantics(child: moving) : Semantics(label: label, image: true, child: moving);
  }

  /// His head out of the whole picture, on the face's mint circle: the same
  /// cut as assets/mascot/face.svg.
  Widget _round(Widget body, double diameter) {
    final scale = diameter / 264;
    return ClipOval(
      child: ColoredBox(
        color: const Color(0xFFBFE6D3),
        child: Stack(
          children: [
            Positioned(left: -68 * scale, top: -44 * scale, width: 400 * scale, height: 500 * scale, child: body),
          ],
        ),
      ),
    );
  }
}

/// A wait: Ko Toe Pwar at work, with what he is doing in [title]. It comes up
/// after a moment, so a fast answer doesn't make him flash by. [size] is made
/// smaller where there is little room.
class MascotWait extends StatelessWidget {
  const MascotWait({
    super.key,
    required this.pose,
    required this.motion,
    required this.title,
    this.subtitle,
    this.size = 240,
  });

  final MascotPose pose;
  final MascotMotion motion;
  final String title;
  final String? subtitle;
  final double size;

  @override
  Widget build(BuildContext context) {
    final subtitle = this.subtitle;
    return AfterAMoment(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Mascot(pose, motion: motion, loop: true, size: mascotSizeFor(context, size)),
          const SizedBox(height: 16),
          Semantics(
            liveRegion: true,
            child: Text(
              title,
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, height: 1.4),
            ),
          ),
          if (subtitle != null) ...[
            const SizedBox(height: 6),
            Text(
              subtitle,
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 13, height: 1.5, color: Theme.of(context).colorScheme.onSurfaceVariant),
            ),
          ],
        ],
      ),
    );
  }
}

/// Ko Toe Pwar with his words in a speech bubble beside him. [size] is made
/// smaller where there is little room.
class MascotSays extends StatelessWidget {
  const MascotSays({
    super.key,
    required this.pose,
    required this.motion,
    required this.text,
    this.loop = false,
    this.size = 120,
  });

  final MascotPose pose;
  final MascotMotion motion;
  final String text;
  final bool loop;
  final double size;

  @override
  Widget build(BuildContext context) => Row(
        children: [
          Mascot(pose, motion: motion, loop: loop, size: mascotSizeFor(context, size)),
          const SizedBox(width: 10),
          Flexible(
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: speechBubble),
              child: Semantics(
                liveRegion: true,
                child: Text(text, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w500, height: 1.5)),
              ),
            ),
          ),
        ],
      );
}

/// The corners of what he says: the small one is on his side.
const speechBubble = BorderRadius.only(
  topLeft: Radius.circular(18),
  topRight: Radius.circular(18),
  bottomLeft: Radius.circular(6),
  bottomRight: Radius.circular(18),
);

/// Shows [child] after about 300 ms, in its place from the start.
class AfterAMoment extends StatelessWidget {
  const AfterAMoment({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => TweenAnimationBuilder<double>(
        tween: Tween(begin: 0, end: 1),
        duration: const Duration(milliseconds: 450),
        curve: const Interval(2 / 3, 1),
        builder: (context, opacity, child) => Opacity(opacity: opacity, child: child),
        child: child,
      );
}
