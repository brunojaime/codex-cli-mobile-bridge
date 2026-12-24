import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

/// A machine of the fleet as the dashboard needs it.
class PanelHost {
  const PanelHost({required this.key, required this.label, this.url});

  /// Name in the fleet registry: `mac`, `lenovo`, `batata`.
  final String key;
  final String label;

  /// Address for the app. Null: the fleet does not say how to get there.
  final String? url;
}

class PanelHosts {
  const PanelHosts({this.hosts = const [], this.aliases = const {}});

  final List<PanelHost> hosts;

  /// Other addresses already known to be one of [hosts] (url -> key).
  final Map<String, String> aliases;
}

/// The machines kept on the phone, so the dashboard reads all of them right
/// away and still shows the others when the connected one is off.
class PanelHostsStore {
  static const _key = 'panel.hosts';

  Future<PanelHosts> load() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final raw = prefs.getString(_key);
      if (raw == null) return const PanelHosts();
      final data = jsonDecode(raw) as Map<String, dynamic>;
      return PanelHosts(
        hosts: [
          for (final item in (data['hosts'] as List).cast<Map<String, dynamic>>())
            PanelHost(
              key: item['key'] as String,
              label: item['label'] as String,
              url: item['url'] as String?,
            ),
        ],
        aliases: Map<String, String>.from(data['aliases'] as Map),
      );
    } catch (_) {
      return const PanelHosts(); // The fleet says it again in a moment.
    }
  }

  Future<void> save(PanelHosts value) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(
        _key,
        jsonEncode({
          'hosts': [
            for (final host in value.hosts)
              {'key': host.key, 'label': host.label, 'url': host.url},
          ],
          'aliases': value.aliases,
        }),
      );
    } catch (_) {/* Only a shortcut for the next start. */}
  }
}
