import 'package:shared_preferences/shared_preferences.dart';

/// How a notice about delegated work opens: spoken in voice mode or as the
/// written chat. The last button Bruno pressed («Escuchar» / «Leer») stays as
/// the phone's preference until he changes it.
enum DelegatedNoticeMode { voice, text }

/// Notification action ids for delegated-work notices.
const String delegatedListenActionId = 'delegated_listen';
const String delegatedReadActionId = 'delegated_read';

/// The action pressed wins; a plain tap follows the saved preference.
DelegatedNoticeMode resolveDelegatedNoticeOpen(
    String? actionId, DelegatedNoticeMode saved) {
  if (actionId == delegatedListenActionId) return DelegatedNoticeMode.voice;
  if (actionId == delegatedReadActionId) return DelegatedNoticeMode.text;
  return saved;
}

abstract class DelegatedNoticePreference {
  Future<DelegatedNoticeMode> read();
  Future<void> write(DelegatedNoticeMode mode);
}

class SharedPrefsDelegatedNoticePreference implements DelegatedNoticePreference {
  const SharedPrefsDelegatedNoticePreference();

  static const _key = 'delegated_notice_open_mode_v1';

  @override
  Future<DelegatedNoticeMode> read() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      return prefs.getString(_key) == 'voice'
          ? DelegatedNoticeMode.voice
          : DelegatedNoticeMode.text;
    } catch (_) {
      return DelegatedNoticeMode.text;
    }
  }

  @override
  Future<void> write(DelegatedNoticeMode mode) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(
          _key, mode == DelegatedNoticeMode.voice ? 'voice' : 'text');
    } catch (_) {
      // Without storage the choice only lasts for this tap.
    }
  }
}

class MemoryDelegatedNoticePreference implements DelegatedNoticePreference {
  MemoryDelegatedNoticePreference([this.mode = DelegatedNoticeMode.text]);
  DelegatedNoticeMode mode;

  @override
  Future<DelegatedNoticeMode> read() async => mode;

  @override
  Future<void> write(DelegatedNoticeMode value) async => mode = value;
}
