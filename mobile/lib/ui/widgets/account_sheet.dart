import 'package:material_ui/material_ui.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../logic/blocs/session_cubit.dart';
import '../../repositories/auth_repository.dart';

/// Shows who is logged in, and on which server, with a button to log out.
class AccountSheet extends StatelessWidget {
  const AccountSheet({super.key});

  static Future<void> show(BuildContext context) {
    final session = context.read<SessionCubit>();
    if (session.state.user == null) session.loadUser();
    return showModalBottomSheet<void>(context: context, builder: (_) => const AccountSheet());
  }

  @override
  Widget build(BuildContext context) {
    final user = context.watch<SessionCubit>().state.user;
    final server = Uri.parse(context.read<AuthRepository>().apiClient.baseUrl).authority;
    return SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          ListTile(
            leading: const Icon(Icons.account_circle),
            title: Text(user?.username ?? 'Logged in'),
            subtitle: Text([?user?.email, 'Server: $server'].join('\n')),
          ),
          ListTile(
            leading: const Icon(Icons.logout),
            title: const Text('Log out'),
            onTap: () => context.read<SessionCubit>().logOut(),
          ),
        ],
      ),
    );
  }
}
