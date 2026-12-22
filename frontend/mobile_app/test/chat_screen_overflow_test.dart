import 'package:codex_mobile_frontend/src/models/agent_configuration.dart';
import 'package:codex_mobile_frontend/src/models/agent_profile.dart';
import 'package:codex_mobile_frontend/src/models/chat_message.dart';
import 'package:codex_mobile_frontend/src/models/chat_session_summary.dart';
import 'package:codex_mobile_frontend/src/models/conversation_product.dart';
import 'package:codex_mobile_frontend/src/models/current_run_execution.dart';
import 'package:codex_mobile_frontend/src/models/domain_factory.dart';
import 'package:codex_mobile_frontend/src/models/chat_turn_summary.dart';
import 'package:codex_mobile_frontend/src/models/project_documents.dart';
import 'package:codex_mobile_frontend/src/models/reviewer_lifecycle_state.dart';
import 'package:codex_mobile_frontend/src/models/session_detail.dart';
import 'package:codex_mobile_frontend/src/models/workspace.dart';
import 'package:codex_mobile_frontend/src/screens/chat_screen.dart';
import 'package:codex_mobile_frontend/src/services/api_client.dart';
import 'package:codex_mobile_frontend/src/services/chat_notification_service.dart';
import 'package:codex_mobile_frontend/src/services/server_profile_store.dart';
import 'package:codex_mobile_frontend/src/state/chat_controller.dart';
import 'package:codex_mobile_frontend/src/widgets/agent_studio_status_button.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'dart:async';

void main() {
  testWidgets(
      'domain factory action is not exposed as a separate toolbar action',
      (WidgetTester tester) async {
    final apiClient = _ChatScreenOverflowApiClient(
      _buildSession(
        workspacePath: '/projects/prueba-17',
        messages: const <ChatMessage>[],
      ),
    );

    await _pumpChatScreen(
      tester,
      width: 1200,
      height: 760,
      session: apiClient.session,
      apiClient: apiClient,
    );

    expect(find.byTooltip('Domain factory'), findsNothing);
    expect(apiClient.domainFactoryStarts, 0);
  });

  testWidgets('domain factory action is absent from compact overflow menu',
      (WidgetTester tester) async {
    final apiClient = _ChatScreenOverflowApiClient(
      _buildSession(
        workspacePath: '/projects/prueba-17',
        messages: const <ChatMessage>[],
      ),
    );

    await _pumpChatScreen(
      tester,
      width: 430,
      height: 760,
      session: apiClient.session,
      apiClient: apiClient,
    );

    await tester.tap(find.byTooltip('Más acciones'));
    await tester.pumpAndSettle();

    expect(find.text('New project'), findsOneWidget);
    expect(find.text('Domain factory'), findsNothing);
    expect(find.text('Domain Factory'), findsNothing);
    expect(apiClient.domainFactoryStarts, 0);
  });

  testWidgets('documents chip opens project charter surface',
      (WidgetTester tester) async {
    final session = _buildSession(
      workspacePath: '/workspace/clinica-norte',
      workspaceName: 'Clinica Norte',
      messages: const <ChatMessage>[],
    );
    final apiClient = _ChatScreenOverflowApiClient(session);
    final documentClient = _ChatScreenProjectDocumentsApiClient();

    await _pumpChatScreen(
      tester,
      width: 900,
      height: 760,
      session: session,
      apiClient: apiClient,
      projectDocumentsClient: documentClient,
    );

    expect(find.text('Documents'), findsOneWidget);
    expect(find.text('Acta de Proyecto'), findsNothing);

    await tester.tap(find.text('Documents'));
    await tester.pumpAndSettle();

    expect(find.text('Acta de Proyecto'), findsWidgets);
    expect(find.text('Latest Preview'), findsOneWidget);
    expect(documentClient.listCalls, 1);
    expect(documentClient.detailCalls, 1);
  });

  testWidgets('conversation context sheet scrolls safely for long content',
      (WidgetTester tester) async {
    final longText = List<String>.filled(
      24,
      'This is a deliberately long conversation-product section used to verify the bottom sheet can scroll without overflowing on short viewports.',
    ).join(' ');
    await _pumpChatScreen(
      tester,
      width: 800,
      height: 420,
      session: _buildSession(
        messages: <ChatMessage>[
          _message(
            id: 'assistant-1',
            text: 'Assistant update',
          ),
        ],
        conversationProduct: ConversationProduct(
          statusLine: 'Generator running',
          description: longText,
          latestUpdate: longText,
          currentFocus: longText,
          nextStep: longText,
        ),
      ),
    );

    await tester.tap(find.byTooltip('Más acciones'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('What are we doing?'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('What are we doing?'));
    await tester.pumpAndSettle();

    final bottomSheet = find.byType(BottomSheet);
    expect(
      find.descendant(
        of: bottomSheet,
        matching: find.text('Summary'),
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('conversation-context-scroll-view')),
      findsOneWidget,
    );
    final bottomSheetScrollable = find.descendant(
      of: bottomSheet,
      matching: find.byType(Scrollable),
    );
    expect(bottomSheetScrollable, findsOneWidget);

    await tester.scrollUntilVisible(
      find.descendant(
        of: bottomSheet,
        matching: find.text('Next step'),
      ),
      120,
      scrollable: bottomSheetScrollable,
    );
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
  });

  testWidgets('agent studio model override can be set and cleared',
      (WidgetTester tester) async {
    final apiClient = _ChatScreenOverflowApiClient(
      _buildSession(
        messages: <ChatMessage>[
          _message(
            id: 'assistant-1',
            text: 'Assistant update',
          ),
        ],
      ),
    );

    await _pumpChatScreen(
      tester,
      width: 800,
      height: 760,
      session: apiClient.session,
      apiClient: apiClient,
    );

    await tester.tap(find.byType(AgentStudioStatusButton));
    await tester.pumpAndSettle();

    final agentStudioSheet = find.byType(BottomSheet);
    final agentStudioScrollable = find
        .descendant(
          of: agentStudioSheet,
          matching: find.byType(Scrollable),
        )
        .last;
    final saveButton = find.descendant(
      of: agentStudioSheet,
      matching: find.widgetWithText(FilledButton, 'Save'),
    );

    await tester.enterText(
      find.byKey(const ValueKey<String>('agent-model-generator')),
      'gpt-5.4-mini',
    );
    await tester.scrollUntilVisible(saveButton, 120,
        scrollable: agentStudioScrollable);
    await tester.tap(saveButton);
    await tester.pumpAndSettle();

    expect(
      apiClient.session.agentConfiguration.byId(AgentId.generator)?.model,
      'gpt-5.4-mini',
    );

    await tester.tap(find.byType(AgentStudioStatusButton));
    await tester.pumpAndSettle();

    await tester.enterText(
      find.byKey(const ValueKey<String>('agent-model-generator')),
      '',
    );
    await tester.scrollUntilVisible(saveButton, 120,
        scrollable: agentStudioScrollable);
    await tester.tap(saveButton);
    await tester.pumpAndSettle();

    expect(
      apiClient.session.agentConfiguration.byId(AgentId.generator)?.model,
      isNull,
    );
    final generatorPayload = (apiClient.session.agentConfiguration
            .toJson()['agents'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .firstWhere((agent) => agent['agent_id'] == 'generator');
    expect(generatorPayload.containsKey('model'), isFalse);
  });

  testWidgets('agent studio switches Codex to Claude and back',
      (WidgetTester tester) async {
    final apiClient = _ChatScreenOverflowApiClient(
      _buildSession(
        messages: <ChatMessage>[
          _message(
            id: 'assistant-1',
            text: 'Assistant update',
          ),
        ],
      ),
    );

    await _pumpChatScreen(
      tester,
      width: 800,
      height: 760,
      session: apiClient.session,
      apiClient: apiClient,
    );

    await tester.tap(find.byType(AgentStudioStatusButton));
    await tester.pumpAndSettle();

    final agentStudioSheet = find.byType(BottomSheet);
    final agentStudioScrollable = find
        .descendant(
          of: agentStudioSheet,
          matching: find.byType(Scrollable),
        )
        .last;
    final saveButton = find.descendant(
      of: agentStudioSheet,
      matching: find.widgetWithText(FilledButton, 'Save'),
    );

    await tester.tap(
        find.byKey(const ValueKey<String>('agent-engine-generator-codex')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Claude Code').last);
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(saveButton, 120,
        scrollable: agentStudioScrollable);
    await tester.tap(saveButton);
    await tester.pumpAndSettle();

    expect(
      apiClient.session.agentConfiguration.byId(AgentId.generator)?.model,
      'claude-opus-5-6',
    );

    await tester.tap(find.byType(AgentStudioStatusButton));
    await tester.pumpAndSettle();

    await tester.tap(
        find.byKey(const ValueKey<String>('agent-engine-generator-claude')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Codex').last);
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(saveButton, 120,
        scrollable: agentStudioScrollable);
    await tester.tap(saveButton);
    await tester.pumpAndSettle();

    expect(
      apiClient.session.agentConfiguration.byId(AgentId.generator)?.model,
      isNull,
    );
    final generatorPayload = (apiClient.session.agentConfiguration
            .toJson()['agents'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .firstWhere((agent) => agent['agent_id'] == 'generator');
    expect(generatorPayload.containsKey('model'), isFalse);
  });

  testWidgets('project actions expose deployments and notifications beside chats', (tester) async {
    final session = _buildSession(messages: const <ChatMessage>[]);
    await _pumpChatScreen(tester, session: session, width: 430, height: 932,
      sidebarWorkspaces: const [Workspace(name: 'Workspace A', path: '/workspace/a')]);
    await tester.tap(find.byTooltip('Proyectos'));
    await tester.pumpAndSettle();
    expect(find.text('Deploys'), findsOneWidget);
    expect(find.text('Notificaciones'), findsOneWidget);
    expect(find.text('Backlog'), findsOneWidget);
    await tester.tap(find.byTooltip('Project actions for Workspace A'));
    await tester.pumpAndSettle();
    expect(find.text('Deploys · Dev / QA / Pro'), findsOneWidget);
    expect(find.text('Notificaciones del proyecto'), findsOneWidget);
    expect(find.text('Backlog del proyecto'), findsOneWidget);
    await tester.tap(find.text('Backlog del proyecto'));
    await tester.pumpAndSettle();
    expect(find.text('Workspace A'), findsOneWidget);
    expect(find.text('Todos los proyectos'), findsNothing);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('global deployments are available without selecting a project', (tester) async {
    await _pumpChatScreen(tester, session: _buildSession(messages: const <ChatMessage>[]), width: 430, height: 932);
    await tester.tap(find.byTooltip('Más acciones'));
    await tester.pumpAndSettle();
    expect(find.text('Deploys · Workspace'), findsOneWidget);
    expect(find.text('Backlog · Workspace'), findsOneWidget);
    await tester.tap(find.text('Backlog · Workspace'));
    await tester.pumpAndSettle();
    expect(find.text('Todos los proyectos'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('sidebar session tile shows minimal timeline metadata',
      (WidgetTester tester) async {
    final session = _buildSession(
      title: 'Sanitized Chat',
      createdAt: DateTime(2026, 1, 1, 8),
      updatedAt: DateTime(2026, 1, 2, 17, 43),
      messages: <ChatMessage>[
        _message(
          id: 'latest-real-message',
          text: 'The actual latest chat message',
          createdAt: DateTime(2026, 1, 1, 19, 26),
        ),
      ],
      topicDescription: 'Flaky snapshot tests',
      conversationProduct: const ConversationProduct(
        statusLine: 'Supervisor ready',
        description: 'Sanitized product update for the user.',
      ),
    );
    const rawPreview =
        'QA found a flaky snapshot and reviewer asked for more tests.';

    await _pumpChatScreen(
      tester,
      session: session,
      apiClient: _ChatScreenOverflowApiClient(
        session,
        lastMessagePreviewBySession: const <String, String?>{
          'session-a': rawPreview,
        },
      ),
      sidebarWorkspaces: const <Workspace>[
        Workspace(name: 'Workspace A', path: '/workspace/a'),
      ],
    );

    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();

    final drawer = find.byType(Drawer);
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Supervisor ready', skipOffstage: false),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Flaky snapshot tests', skipOffstage: false),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text(
          'Sanitized product update for the user.',
          skipOffstage: false,
        ),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text(rawPreview, skipOffstage: false),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Último', skipOffstage: false),
      ),
      findsWidgets,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.textContaining('Jan 1', skipOffstage: false),
      ),
      findsWidgets,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.textContaining('Jan 2', skipOffstage: false),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Inicio', skipOffstage: false),
      ),
      findsWidgets,
    );
  });

  for (final legacy in const [false, true]) {
    testWidgets(
        'sidebar shows the real title and a small origin note (legacy: $legacy)',
        (WidgetTester tester) async {
      final session = _buildSession(
        title: legacy
            ? 'Encargo · Ingeniera · Pedido de Bruno (por voz): subir la app'
            : 'Subir la app',
        createdAt: DateTime(2026, 1, 1, 8),
        updatedAt: DateTime(2026, 1, 1, 9),
        messages: const <ChatMessage>[],
      );
      await _pumpChatScreen(
        tester,
        session: session,
        apiClient: _ChatScreenOverflowApiClient(
          session,
          originRoleBySession: legacy
              ? const <String, String>{}
              : const <String, String>{'session-a': 'ingeniera'},
        ),
        sidebarWorkspaces: const <Workspace>[
          Workspace(name: 'Workspace A', path: '/workspace/a'),
        ],
      );
      tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
      await tester.pumpAndSettle();
      final drawer = find.byType(Drawer);
      expect(
        find.descendant(
            of: drawer,
            matching: find.text('Subir la app', skipOffstage: false)),
        findsOneWidget,
      );
      expect(
        find.descendant(
            of: drawer,
            matching: find.textContaining('vía Ingeniera', findRichText: true, skipOffstage: false)),
        findsOneWidget,
      );
      expect(
        find.descendant(
            of: drawer,
            matching: find.textContaining('Encargo', skipOffstage: false)),
        findsNothing,
      );
    });
  }

  testWidgets('chats Bruno opens by hand show no origin note',
      (WidgetTester tester) async {
    final session = _buildSession(
      title: 'Chat de Bruno',
      createdAt: DateTime(2026, 1, 1, 8),
      updatedAt: DateTime(2026, 1, 1, 9),
      messages: const <ChatMessage>[],
    );
    await _pumpChatScreen(
      tester,
      session: session,
      apiClient: _ChatScreenOverflowApiClient(session),
      sidebarWorkspaces: const <Workspace>[
        Workspace(name: 'Workspace A', path: '/workspace/a'),
      ],
    );
    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();
    expect(
      find.textContaining('vía ', findRichText: true, skipOffstage: false),
      findsNothing,
    );
  });

  for (final profileId in const [
    'whatsapp_intake_planner',
    'whatsapp_intake_conversation',
    'whatsapp_intake_execution',
  ]) {
    testWidgets('sidebar colors $profileId titles with their profile color',
        (WidgetTester tester) async {
      const whatsappGreen = Color(0xFF25D366);
      final session = _buildSession(
        title: 'WhatsApp · Add project indicator',
        messages: const <ChatMessage>[],
        agentProfileId: profileId,
        agentProfileName: 'WhatsApp Intake',
        agentProfileColor: '#25D366',
      );

      await _pumpChatScreen(
        tester,
        session: session,
        apiClient: _ChatScreenOverflowApiClient(session),
        sidebarWorkspaces: const <Workspace>[
          Workspace(name: 'Workspace A', path: '/workspace/a'),
        ],
      );

      tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
      await tester.pumpAndSettle();

      final title = tester.widget<Text>(
        find.descendant(
          of: find.byType(Drawer),
          matching: find.text(
            'WhatsApp · Add project indicator',
            skipOffstage: false,
          ),
        ),
      );
      expect(title.style?.color, whatsappGreen);
    });
  }

  testWidgets('sidebar session tiles sort by last message and hide metadata',
      (WidgetTester tester) async {
    final sameLastMessageAt = DateTime.utc(2026, 1, 1, 12);
    final sessions = <SessionDetail>[
      _buildSession(
        id: 'oldest',
        title: 'Oldest',
        messages: <ChatMessage>[
          _message(
            id: 'oldest-message',
            text: 'Oldest latest message',
            createdAt: DateTime.utc(2026, 1, 1, 9),
          ),
        ],
        createdAt: DateTime.utc(2026, 1, 1, 8),
        updatedAt: DateTime.utc(2026, 1, 1, 16),
        topicDescription: 'Hidden oldest topic',
        conversationProduct: const ConversationProduct(
          statusLine: 'Hidden oldest status',
          description: 'Hidden oldest description',
        ),
      ),
      _buildSession(
        id: 'a-id',
        title: 'Id A',
        messages: <ChatMessage>[
          _message(
            id: 'a-id-message',
            text: 'A id latest message',
            createdAt: sameLastMessageAt,
          ),
        ],
        createdAt: DateTime.utc(2026, 1, 1, 10),
        updatedAt: DateTime.utc(2026, 1, 1, 15),
        topicDescription: 'Hidden id a topic',
        conversationProduct: const ConversationProduct(
          statusLine: 'Hidden id a status',
          description: 'Hidden id a description',
        ),
      ),
      _buildSession(
        id: 'z-id',
        title: 'Id Z',
        messages: <ChatMessage>[
          _message(
            id: 'z-id-message',
            text: 'Z id latest message',
            createdAt: sameLastMessageAt,
          ),
        ],
        createdAt: DateTime.utc(2026, 1, 1, 10),
        updatedAt: DateTime.utc(2026, 1, 1, 14),
        topicDescription: 'Hidden id z topic',
        conversationProduct: const ConversationProduct(
          statusLine: 'Hidden id z status',
          description: 'Hidden id z description',
        ),
      ),
      _buildSession(
        id: 'created-newer',
        title: 'Created newer',
        messages: <ChatMessage>[
          _message(
            id: 'created-newer-message',
            text: 'Created newer latest message',
            createdAt: sameLastMessageAt,
          ),
        ],
        createdAt: DateTime.utc(2026, 1, 1, 11),
        updatedAt: DateTime.utc(2026, 1, 1, 13),
        topicDescription: 'Hidden created topic',
        conversationProduct: const ConversationProduct(
          statusLine: 'Hidden created status',
          description: 'Hidden created description',
        ),
      ),
      _buildSession(
        id: 'updated-newer',
        title: 'Message latest',
        messages: <ChatMessage>[
          _message(
            id: 'message-latest-message',
            text: 'Actually newest message',
            createdAt: DateTime.utc(2026, 1, 1, 13),
          ),
        ],
        createdAt: DateTime.utc(2026, 1, 1, 7),
        updatedAt: DateTime.utc(2026, 1, 1, 6),
        topicDescription: 'Hidden updated topic',
        conversationProduct: const ConversationProduct(
          statusLine: 'Hidden updated status',
          description: 'Hidden updated description',
        ),
      ),
      _buildSession(
        id: 'empty-metadata-newer',
        title: 'Empty metadata newer',
        messages: const <ChatMessage>[],
        createdAt: DateTime.utc(2026, 1, 1, 10, 30),
        updatedAt: DateTime.utc(2026, 1, 3, 8),
        topicDescription: 'Hidden empty topic',
        conversationProduct: const ConversationProduct(
          statusLine: 'Hidden empty status',
          description: 'Hidden empty description',
        ),
      ),
    ];
    const previews = <String, String?>{
      'oldest': 'Hidden oldest preview',
      'a-id': 'Hidden id a preview',
      'z-id': 'Hidden id z preview',
      'created-newer': 'Hidden created preview',
      'updated-newer': 'Hidden updated preview',
      'empty-metadata-newer': 'Hidden empty preview',
    };

    await _pumpChatScreen(
      tester,
      width: 430,
      height: 760,
      session: sessions.first,
      apiClient: _ChatScreenOverflowApiClient(
        sessions.first,
        additionalSessions: sessions.skip(1).toList(),
        lastMessagePreviewBySession: previews,
      ),
      sidebarWorkspaces: const <Workspace>[
        Workspace(name: 'Workspace A', path: '/workspace/a'),
      ],
    );

    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();

    final drawer = find.byType(Drawer);
    final expectedOrder = <String>[
      'Message latest',
      'Created newer',
      'Id Z',
      'Id A',
      'Empty metadata newer',
      'Oldest',
    ];
    var previousTop = -1.0;
    for (final title in expectedOrder) {
      final titleFinder = find.descendant(
        of: drawer,
        matching: find.text(title, skipOffstage: false),
      );
      expect(titleFinder, findsOneWidget);
      final top = tester.getTopLeft(titleFinder).dy;
      expect(top, greaterThan(previousTop));
      previousTop = top;
    }
    for (final hiddenText in <String>[
      'Hidden oldest status',
      'Hidden id a topic',
      'Hidden id z description',
      'Hidden created preview',
      'Hidden updated preview',
      'Hidden empty status',
      'Hidden empty preview',
    ]) {
      expect(
        find.descendant(
          of: drawer,
          matching: find.text(hiddenText, skipOffstage: false),
        ),
        findsNothing,
      );
    }
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Último', skipOffstage: false),
      ),
      findsNWidgets(expectedOrder.length),
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.textContaining('Jan 3', skipOffstage: false),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Inicio', skipOffstage: false),
      ),
      findsNWidgets(expectedOrder.length),
    );
  });

  testWidgets('app bar subtitle includes conversation product status line',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      width: 800,
      session: _buildSession(
        messages: const <ChatMessage>[],
        conversationProduct: const ConversationProduct(
          statusLine: 'Supervisor queued next',
          description: 'Sanitized summary',
        ),
      ),
    );

    expect(find.textContaining('Supervisor queued next'), findsOneWidget);
  });

  testWidgets('turn summaries tab shows summary content and provenance',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      width: 800,
      session: _buildSession(
        messages: const <ChatMessage>[],
        turnSummariesEnabled: true,
        turnSummaries: <ChatTurnSummary>[
          ChatTurnSummary(
            id: 'turn-summary-1',
            content: 'The team enabled the summarizer and added provenance UI.',
            sourceMessageIds: <String>['user-1', 'assistant-1'],
            sourceMessages: <ChatTurnSummarySourceMessage>[
              ChatTurnSummarySourceMessage(
                messageId: 'user-1',
                isUser: true,
                authorType: ChatMessageAuthorType.human,
                agentId: AgentId.user,
                agentType: AgentType.human,
                agentLabel: 'User',
                content: 'Please add a summarizer tab with provenance details.',
                status: ChatMessageStatus.completed,
                createdAt: DateTime.utc(2026, 1, 1, 12, 1),
              ),
              ChatTurnSummarySourceMessage(
                messageId: 'assistant-1',
                isUser: false,
                authorType: ChatMessageAuthorType.assistant,
                agentId: AgentId.generator,
                agentType: AgentType.generator,
                agentLabel: 'Generator',
                content:
                    'Implemented the turn summary view and stored immutable provenance snapshots.',
                status: ChatMessageStatus.completed,
                createdAt: DateTime.utc(2026, 1, 1, 12, 2),
              ),
            ],
            createdAt: DateTime.utc(2026, 1, 1, 12, 3),
            updatedAt: DateTime.utc(2026, 1, 1, 12, 3),
          ),
        ],
      ),
    );

    await tester.tap(find.text('Chat summary').first);
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('The team enabled the summarizer and added provenance UI.'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();

    expect(
      find.text('The team enabled the summarizer and added provenance UI.'),
      findsOneWidget,
    );
    expect(find.text('Provenance'), findsNothing);
    expect(
      find.text('Please add a summarizer tab with provenance details.'),
      findsNothing,
    );

    await tester.tap(find.text('Show 2 source messages'));
    await tester.pumpAndSettle();

    expect(find.text('Provenance'), findsOneWidget);
    expect(find.textContaining('User'), findsWidgets);
    expect(find.textContaining('Generator'), findsWidgets);
    expect(
      find.text('Please add a summarizer tab with provenance details.'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Implemented the turn summary view'),
      findsOneWidget,
    );
  });

  testWidgets('large summary provenance stays collapsed and paged on mobile',
      (WidgetTester tester) async {
    final sourceMessages = List<ChatTurnSummarySourceMessage>.generate(
      114,
      (index) => ChatTurnSummarySourceMessage(
        messageId: 'source-$index',
        isUser: index.isEven,
        authorType: index.isEven
            ? ChatMessageAuthorType.human
            : ChatMessageAuthorType.assistant,
        agentId: index.isEven ? AgentId.user : AgentId.generator,
        agentType: index.isEven ? AgentType.human : AgentType.generator,
        content: 'Large provenance source $index',
        status: ChatMessageStatus.completed,
        createdAt: DateTime.utc(2026, 1, 1, 12, index % 60),
      ),
    );
    await _pumpChatScreen(
      tester,
      width: 390,
      session: _buildSession(
        messages: const <ChatMessage>[],
        turnSummariesEnabled: true,
        turnSummaries: <ChatTurnSummary>[
          ChatTurnSummary(
            id: 'turn-summary-large',
            content: 'Large summary remains quick to scan.',
            sourceMessageIds:
                sourceMessages.map((message) => message.messageId).toList(),
            sourceMessages: sourceMessages,
            createdAt: DateTime.utc(2026, 1, 1, 13),
            updatedAt: DateTime.utc(2026, 1, 1, 13),
          ),
        ],
      ),
    );

    await tester.tap(find.text('Chat summary').first);
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('Show 114 source messages'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.ensureVisible(find.text('Show 114 source messages'));
    await tester.pumpAndSettle();

    expect(find.text('Large provenance source 0'), findsNothing);
    await tester.tap(find.text('Show 114 source messages'));
    await tester.pumpAndSettle();

    expect(find.text('Large provenance source 0'), findsOneWidget);
    expect(find.text('Large provenance source 7'), findsOneWidget);
    expect(find.text('Large provenance source 8'), findsNothing);
    expect(find.text('Show more (106 remaining)'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'short viewport keeps reviewer banner, empty state, and composer scrollable',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      session: _buildSession(messages: const <ChatMessage>[]),
    );

    expect(tester.takeException(), isNull);
    expect(find.byType(CustomScrollView), findsOneWidget);
    expect(find.text('Safety Reviewer running'), findsOneWidget);
    expect(find.text('Run history'), findsNothing);
    expect(find.text('Escribí un mensaje · / para comandos'), findsOneWidget);

    await tester.ensureVisible(
      find.text('¿En qué trabajamos?', skipOffstage: false),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    await tester.ensureVisible(
      find.text('Safety Reviewer running', skipOffstage: false),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'short viewport with messages still keeps status panels reachable by scrolling',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      locale: const Locale('en', 'US'),
      session: _buildSession(
        messages: <ChatMessage>[
          _message(
            id: 'user-1',
            text: 'User prompt',
            isUser: true,
            authorType: ChatMessageAuthorType.human,
            agentId: AgentId.user,
            agentType: AgentType.human,
          ),
          _message(
            id: 'assistant-1',
            text: 'Assistant update',
          ),
        ],
      ),
    );

    expect(tester.takeException(), isNull);
    expect(find.text('Run history'), findsNothing);

    await tester.scrollUntilVisible(
      find.text('Assistant update'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    await tester.ensureVisible(
      find.text('Safety Reviewer running', skipOffstage: false),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets('chat screen inserts date separators when messages span days',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      locale: const Locale('en', 'US'),
      height: 760,
      session: _buildSession(
        messages: <ChatMessage>[
          _message(
            id: 'user-day-1',
            text: 'First day prompt',
            isUser: true,
            authorType: ChatMessageAuthorType.human,
            agentId: AgentId.user,
            agentType: AgentType.human,
            createdAt: DateTime(2026, 1, 1, 10),
          ),
          _message(
            id: 'assistant-day-1',
            text: 'First day reply',
            createdAt: DateTime(2026, 1, 1, 11),
          ),
          _message(
            id: 'assistant-day-2',
            text: 'Second day reply',
            createdAt: DateTime(2026, 1, 2, 9),
          ),
        ],
      ),
    );

    await tester.scrollUntilVisible(
      find.text('First day reply'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();

    expect(find.text('First day reply'), findsOneWidget);

    await tester.scrollUntilVisible(
      find.text('Second day reply'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();

    expect(find.text('Second day reply'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'keyboard inset keeps composer compressed while the body remains scrollable',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      keyboardInsetBottom: 220,
      session: _buildSession(
        messages: <ChatMessage>[
          _message(
            id: 'user-1',
            text: 'User ping',
            isUser: true,
            authorType: ChatMessageAuthorType.human,
            agentId: AgentId.user,
            agentType: AgentType.human,
          ),
          _message(
            id: 'assistant-1',
            text: 'Assistant reply',
          ),
        ],
      ),
    );

    expect(tester.takeException(), isNull);
    expect(find.text('Escribí un mensaje · / para comandos'), findsOneWidget);

    await tester.scrollUntilVisible(
      find.text('Assistant reply'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    await tester.ensureVisible(
      find.text('Safety Reviewer running', skipOffstage: false),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets('messages can be collapsed independently in chat screen',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      height: 2600,
      session: _buildSession(
        messages: <ChatMessage>[
          _message(
            id: 'user-a',
            text:
                'User-authored note that should still be individually collapsible.'
                '${'\nline' * 12}',
            isUser: true,
            authorType: ChatMessageAuthorType.human,
            agentId: AgentId.user,
            agentType: AgentType.human,
          ),
          _message(
            id: 'assistant-a',
            text: 'First visible message${'\nline' * 12}',
          ),
          _message(
            id: 'assistant-b',
            text: 'Second visible message${'\nline' * 12}',
          ),
        ],
      ),
    );

    final userBubble = find.byKey(const ValueKey<String>('chat-bubble-user-a'));
    final firstBubble =
        find.byKey(const ValueKey<String>('chat-bubble-assistant-a'));
    final secondBubble =
        find.byKey(const ValueKey<String>('chat-bubble-assistant-b'));

    expect(tester.takeException(), isNull);
    await tester.scrollUntilVisible(
      find.textContaining(
        'User-authored note that should still be individually collapsible.',
      ),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();
    await tester.drag(_chatBodyScrollable(), const Offset(0, 96));
    await tester.pumpAndSettle();

    expect(userBubble, findsOneWidget);
    expect(firstBubble, findsOneWidget);

    await tester.tap(
      find.descendant(
        of: userBubble,
        matching: find.text('Contraer'),
      ),
    );
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(
      find.descendant(of: userBubble, matching: find.text('Expandir')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: userBubble, matching: find.text('Message collapsed')),
      findsOneWidget,
    );
    expect(find.textContaining('First visible message'), findsOneWidget);

    await tester.tap(
      find.descendant(
        of: firstBubble,
        matching: find.text('Contraer'),
      ),
    );
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(
      find.descendant(of: firstBubble, matching: find.text('Expandir')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: firstBubble,
        matching: find.text('Message collapsed'),
      ),
      findsOneWidget,
    );

    await tester.scrollUntilVisible(
      find.textContaining('Second visible message'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();

    expect(secondBubble, findsOneWidget);
    expect(
      find.descendant(of: secondBubble, matching: find.text('Contraer')),
      findsOneWidget,
    );
    expect(find.textContaining('Second visible message'), findsOneWidget);
  });

  testWidgets(
      'collapse specialists can switch back to show all messages from the placeholder',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      session: _buildSession(
        displayMode: AgentDisplayMode.collapseSpecialists,
        messages: <ChatMessage>[
          _message(
            id: 'reviewer-hidden',
            text: 'Reviewer-only content',
            isUser: true,
            authorType: ChatMessageAuthorType.reviewerCodex,
            agentId: AgentId.reviewer,
            agentType: AgentType.reviewer,
            visibility: AgentVisibilityMode.collapsed,
          ),
        ],
      ),
    );

    expect(tester.takeException(), isNull);
    expect(find.text('¿En qué trabajamos?'), findsNothing);
    expect(find.text('Run history'), findsNothing);
    expect(find.text('Escribí un mensaje · / para comandos'), findsOneWidget);

    await tester.ensureVisible(
      find.text('Messages hidden in this view', skipOffstage: false),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(
      find.textContaining('Collapse specialists', skipOffstage: false),
      findsOneWidget,
    );
    await tester.scrollUntilVisible(
      find.text('Show all messages', skipOffstage: false),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Show all messages', skipOffstage: false));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Messages hidden in this view'), findsNothing);
    await tester.scrollUntilVisible(
      find.text('Reviewer-only content'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Reviewer-only content'), findsOneWidget);
  });

  testWidgets(
      'summary only can switch back to show all messages from the placeholder',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      session: _buildSession(
        displayMode: AgentDisplayMode.summaryOnly,
        messages: <ChatMessage>[
          _message(
            id: 'generator-message',
            text: 'Generator content',
          ),
          _message(
            id: 'reviewer-message',
            text: 'Reviewer content',
            isUser: true,
            authorType: ChatMessageAuthorType.reviewerCodex,
            agentId: AgentId.reviewer,
            agentType: AgentType.reviewer,
          ),
        ],
      ),
    );

    expect(tester.takeException(), isNull);
    expect(find.text('¿En qué trabajamos?'), findsNothing);
    expect(find.text('Run history'), findsNothing);
    expect(find.text('Escribí un mensaje · / para comandos'), findsOneWidget);

    await tester.ensureVisible(
      find.text('Messages hidden in this view', skipOffstage: false),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(
      find.textContaining('Summary only', skipOffstage: false),
      findsOneWidget,
    );
    await tester.scrollUntilVisible(
      find.text('Show all messages', skipOffstage: false),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Show all messages', skipOffstage: false));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Messages hidden in this view'), findsNothing);
    await tester.scrollUntilVisible(
      find.text('Generator content'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Generator content'), findsOneWidget);
    expect(find.text('Reviewer content'), findsOneWidget);
  });

  testWidgets(
      'show all messages CTA keeps filtered placeholder visible through pending, failure, and retry recovery',
      (WidgetTester tester) async {
    final session = _buildSession(
      displayMode: AgentDisplayMode.collapseSpecialists,
      messages: <ChatMessage>[
        _message(
          id: 'reviewer-hidden',
          text: 'Reviewer-only content',
          isUser: true,
          authorType: ChatMessageAuthorType.reviewerCodex,
          agentId: AgentId.reviewer,
          agentType: AgentType.reviewer,
          visibility: AgentVisibilityMode.collapsed,
        ),
      ],
    );
    final pendingUpdate = Completer<SessionDetail>();
    final apiClient = _ChatScreenOverflowApiClient(
      session,
      onUpdateAgentConfiguration: (
        String sessionId,
        AgentConfiguration configuration,
      ) {
        return pendingUpdate.future;
      },
    );

    await _pumpChatScreen(
      tester,
      session: session,
      apiClient: apiClient,
    );

    await tester.scrollUntilVisible(
      find.text('Show all messages', skipOffstage: false),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Show all messages', skipOffstage: false));
    await tester.pump();

    expect(tester.takeException(), isNull);
    expect(find.text('Messages hidden in this view'), findsOneWidget);
    expect(find.text('Updating view...'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.text('Reviewer-only content'), findsNothing);
    expect(
      tester
          .widget<FilledButton>(
            find.widgetWithText(FilledButton, 'Updating view...'),
          )
          .onPressed,
      isNull,
    );
    expect(
      apiClient.session.agentConfiguration.displayMode,
      AgentDisplayMode.collapseSpecialists,
    );

    pendingUpdate.completeError(Exception('Simulated update failure'));
    await tester.pump();
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Messages hidden in this view'), findsOneWidget);
    expect(
      find.textContaining('Failed to update agent configuration'),
      findsOneWidget,
    );
    expect(find.text('Reviewer-only content'), findsNothing);
    expect(
      apiClient.session.agentConfiguration.displayMode,
      AgentDisplayMode.collapseSpecialists,
    );

    apiClient.onUpdateAgentConfiguration = (
      String sessionId,
      AgentConfiguration configuration,
    ) async {
      return apiClient.applyAgentConfiguration(configuration);
    };

    await tester.scrollUntilVisible(
      find.text('Show all messages', skipOffstage: false),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Show all messages', skipOffstage: false));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Messages hidden in this view'), findsNothing);
    expect(
      find.textContaining('Failed to update agent configuration'),
      findsNothing,
    );
    await tester.scrollUntilVisible(
      find.text('Reviewer-only content'),
      120,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();
    expect(find.text('Reviewer-only content'), findsOneWidget);
    expect(apiClient.session.agentConfiguration.displayMode,
        AgentDisplayMode.showAll);
  });

  testWidgets(
      'tall session remains reachable in both directions without run history',
      (WidgetTester tester) async {
    await _pumpChatScreen(
      tester,
      keyboardInsetBottom: 220,
      session: _buildTallSession(),
    );

    expect(tester.takeException(), isNull);
    expect(find.byKey(kChatScreenBodyScrollViewKey), findsOneWidget);
    expect(find.text('Run history'), findsNothing);
    expect(find.textContaining('Completed run run-0004'), findsNothing);
    expect(find.text('Escribí un mensaje · / para comandos'), findsOneWidget);

    await tester.ensureVisible(
      find.text('Safety Reviewer running', skipOffstage: false),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    await tester.scrollUntilVisible(
      find.text('Tail message'),
      180,
      scrollable: _chatBodyScrollable(),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    await tester.ensureVisible(
      find.text('Safety Reviewer running', skipOffstage: false),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets('sidebar can switch between active and archived chats',
      (WidgetTester tester) async {
    final activeSession = _buildSession(
      id: 'session-active',
      title: 'Active Chat',
      messages: const <ChatMessage>[],
    );
    final archivedSession = _buildSession(
      id: 'session-archived',
      title: 'Archived Chat',
      archivedAt: DateTime.utc(2026, 1, 1, 13),
      messages: const <ChatMessage>[],
    );

    await _pumpChatScreen(
      tester,
      session: activeSession,
      apiClient: _ChatScreenOverflowApiClient(
        activeSession,
        additionalSessions: <SessionDetail>[archivedSession],
      ),
      sidebarWorkspaces: const <Workspace>[
        Workspace(name: 'Workspace A', path: '/workspace/a'),
      ],
    );

    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();

    final drawer = find.byType(Drawer);

    expect(
      find.descendant(
        of: drawer,
        matching: find.widgetWithText(SegmentedButton<bool>, 'Activos'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.widgetWithText(SegmentedButton<bool>, 'Archivados'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Active Chat', skipOffstage: false),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Archived Chat', skipOffstage: false),
      ),
      findsNothing,
    );

    await tester.tap(
      find.descendant(of: drawer, matching: find.text('Archivados')),
    );
    await tester.pumpAndSettle();

    expect(
      find.descendant(
        of: drawer,
        matching: find.text(
          'Ver ejecuciones del equipo',
          skipOffstage: false,
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Archived Chat', skipOffstage: false),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Active Chat', skipOffstage: false),
      ),
      findsNothing,
    );
  });

  testWidgets(
      'sidebar limits workspace chats and shows more by recent activity',
      (WidgetTester tester) async {
    final baseTime = DateTime.utc(2026, 1, 1, 12);
    final sessions = List<SessionDetail>.generate(7, (index) {
      final chatNumber = index + 1;
      final timestamp = baseTime.subtract(Duration(minutes: index));
      return _buildSession(
        id: 'session-$chatNumber',
        title: 'Chat $chatNumber',
        messages: const <ChatMessage>[],
        createdAt: timestamp,
        updatedAt: timestamp,
      );
    });

    await _pumpChatScreen(
      tester,
      width: 430,
      height: 760,
      session: sessions.first,
      apiClient: _ChatScreenOverflowApiClient(
        sessions.first,
        additionalSessions: sessions.skip(1).toList(),
      ),
      sidebarWorkspaces: const <Workspace>[
        Workspace(name: 'Workspace A', path: '/workspace/a'),
      ],
    );

    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();

    final drawer = find.byType(Drawer);
    for (var chatNumber = 1; chatNumber <= 5; chatNumber += 1) {
      expect(
        find.descendant(
          of: drawer,
          matching: find.text('Chat $chatNumber', skipOffstage: false),
        ),
        findsOneWidget,
      );
    }
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Chat 6', skipOffstage: false),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Show 2 more', skipOffstage: false),
      ),
      findsOneWidget,
    );

    await tester.ensureVisible(find.text('Show 2 more'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Show 2 more'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(
      find.descendant(of: drawer, matching: find.text('Chat 7')),
    );
    await tester.pumpAndSettle();

    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Chat 6', skipOffstage: false),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Chat 7', skipOffstage: false),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Show 2 more', skipOffstage: false),
      ),
      findsNothing,
    );
  });

  testWidgets('sidebar project can be unpinned while chats stay visible',
      (WidgetTester tester) async {
    SharedPreferences.setMockInitialValues(<String, Object>{});

    final session = _buildSession(
      title: 'Pinned Chat',
      messages: const <ChatMessage>[],
    );

    await _pumpChatScreen(
      tester,
      session: session,
      sidebarWorkspaces: const <Workspace>[
        Workspace(name: 'Workspace A', path: '/workspace/a'),
      ],
    );

    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();

    final drawer = find.byType(Drawer);
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Pinned Chat', skipOffstage: false),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Todavía no hay proyectos fijados', skipOffstage: false),
      ),
      findsNothing,
    );

    await tester.tap(
      find.byTooltip('Project actions for Workspace A'),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Unpin project'));
    await tester.pumpAndSettle();

    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Pinned Chat', skipOffstage: false),
      ),
      findsOneWidget,
    );

    final preferences = await SharedPreferences.getInstance();
    expect(
      preferences.getStringList('sidebar_workspaces::http://localhost:8000'),
      isEmpty,
    );

    final persistedWorkspaces = await ServerProfileStore()
        .loadSidebarWorkspaces('http://localhost:8000');
    expect(persistedWorkspaces, isEmpty);

    await _pumpChatScreen(
      tester,
      session: session,
      sidebarWorkspaces: persistedWorkspaces,
    );

    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();

    final rebuiltDrawer = find.byType(Drawer);
    expect(
      find.descendant(
        of: rebuiltDrawer,
        matching: find.text('Pinned Chat', skipOffstage: false),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: rebuiltDrawer,
        matching: find.text('Todavía no hay proyectos fijados', skipOffstage: false),
      ),
      findsNothing,
    );
  });

  testWidgets('sidebar shows chats for workspace paths no longer discoverable',
      (WidgetTester tester) async {
    final session = _buildSession(
      title: 'Recovered Chat',
      workspacePath: '/missing/recovered-project',
      workspaceName: 'Recovered Project',
      messages: const <ChatMessage>[],
    );
    final apiClient = _ChatScreenOverflowApiClient(
      session,
      workspaces: const <Workspace>[
        Workspace(name: 'Workspace A', path: '/workspace/a'),
      ],
    );
    final controller = ChatController(
      apiClient: apiClient,
      notificationService: const NoopChatNotificationService(),
    );
    addTearDown(controller.dispose);
    await controller.refreshAppState();

    await tester.pumpWidget(
      MaterialApp(
        home: ChatScreen(
          initialApiBaseUrl: 'http://localhost:8000',
          notificationService: const NoopChatNotificationService(),
          controllerOverride: controller,
          enableServerBootstrap: false,
        ),
      ),
    );
    await tester.pumpAndSettle();

    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();

    final drawer = find.byType(Drawer);
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('recovered-project', skipOffstage: false),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text('Recovered Chat', skipOffstage: false),
      ),
      findsOneWidget,
    );
  });

  testWidgets('sidebar shows chats for discoverable unpinned workspaces',
      (WidgetTester tester) async {
    final session = _buildSession(
      title: 'DEV spec-020 - Adjuntos de oficina',
      workspacePath: '/workspace/codex-cli-mobile-bridge-spec-020',
      workspaceName: 'codex-cli-mobile-bridge-spec-020',
      messages: const <ChatMessage>[],
    );
    final apiClient = _ChatScreenOverflowApiClient(
      session,
      workspaces: const <Workspace>[
        Workspace(
          name: 'codex-cli-mobile-bridge',
          path: '/workspace/codex-cli-mobile-bridge',
        ),
        Workspace(
          name: 'codex-cli-mobile-bridge-spec-020',
          path: '/workspace/codex-cli-mobile-bridge-spec-020',
        ),
      ],
    );
    final controller = ChatController(
      apiClient: apiClient,
      notificationService: const NoopChatNotificationService(),
    );
    addTearDown(controller.dispose);
    await controller.refreshAppState();

    await tester.pumpWidget(
      MaterialApp(
        home: ChatScreen(
          initialApiBaseUrl: 'http://localhost:8000',
          notificationService: const NoopChatNotificationService(),
          controllerOverride: controller,
          enableServerBootstrap: false,
        ),
      ),
    );
    await tester.pumpAndSettle();

    tester.state<ScaffoldState>(find.byType(Scaffold)).openDrawer();
    await tester.pumpAndSettle();

    final drawer = find.byType(Drawer);
    expect(
      find.descendant(
        of: drawer,
        matching: find.text(
          'codex-cli-mobile-bridge-spec-020',
          skipOffstage: false,
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: drawer,
        matching: find.text(
          'DEV spec-020 - Adjuntos de oficina',
          skipOffstage: false,
        ),
      ),
      findsOneWidget,
    );
  });
}

Finder _chatBodyScrollable() {
  return find
      .descendant(
        of: find.byKey(kChatScreenBodyScrollViewKey),
        matching: find.byType(Scrollable),
      )
      .first;
}

Future<void> _pumpChatScreen(
  WidgetTester tester, {
  required SessionDetail session,
  ApiClient? apiClient,
  ApiClient? projectDocumentsClient,
  List<Workspace> sidebarWorkspaces = const <Workspace>[],
  Locale? locale,
  double width = 320,
  double height = 520,
  double keyboardInsetBottom = 0,
}) async {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1.0;
  tester.view.viewInsets = FakeViewPadding(bottom: keyboardInsetBottom);
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  addTearDown(tester.view.resetViewInsets);

  final controller = await _seedController(session, apiClient: apiClient);
  addTearDown(controller.dispose);

  await tester.pumpWidget(
    MaterialApp(
      locale: locale,
      supportedLocales: const <Locale>[
        Locale('en', 'US'),
        Locale('es'),
      ],
      home: ChatScreen(
        initialApiBaseUrl: 'http://localhost:8000',
        notificationService: const NoopChatNotificationService(),
        controllerOverride: controller,
        enableServerBootstrap: false,
        initialSidebarWorkspaces: sidebarWorkspaces,
        projectDocumentsClientOverride: projectDocumentsClient,
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<ChatController> _seedController(
  SessionDetail session, {
  ApiClient? apiClient,
}) async {
  final controller = ChatController(
    apiClient: apiClient ?? _ChatScreenOverflowApiClient(session),
    notificationService: const NoopChatNotificationService(),
  );
  await controller.refreshSessions();
  await controller.selectSession(session.id);
  return controller;
}

class _ChatScreenProjectDocumentsApiClient extends ApiClient {
  _ChatScreenProjectDocumentsApiClient()
      : super(baseUrl: 'http://localhost:8000');

  int listCalls = 0;
  int detailCalls = 0;

  @override
  Future<ProjectDocuments> listProjectDocuments({
    String? workspacePath,
    String? draftId,
    String? jobId,
  }) async {
    listCalls += 1;
    return ProjectDocuments.fromJson(<String, dynamic>{
      'workspace_path': workspacePath ?? '/workspace/clinica-norte',
      'workspace_name': 'Clinica Norte',
      'standard': 'project-charter-v1',
      'root': 'docs/project-management',
      'source': 'workspace_path',
      'evidence': <String, dynamic>{'workspacePath': workspacePath},
      'modules': <Map<String, dynamic>>[
        _documentModule('charter', loadByDefault: true, status: 'ready'),
        _documentModule('wbs', status: 'dormant'),
        _documentModule('roles', status: 'dormant'),
        _documentModule('risks', status: 'dormant'),
        _documentModule('alternatives', status: 'dormant'),
      ],
      'charter': <String, dynamic>{
        'path': 'docs/project-management/acta/current/acta.md',
        'status': 'draft',
        'latest_render': 'docs/project-management/acta/current/render.html',
        'latest_release': null,
        'validation': <String, dynamic>{'ok': true, 'blocking_count': 0},
        'render': <String, dynamic>{
          'path': 'docs/project-management/acta/current/render.html',
          'exists': true,
          'source_hash': 'source-hash',
          'render_hash': 'render-hash',
          'status': 'fresh',
        },
      },
    });
  }

  @override
  Future<ProjectDocumentCharterDetail> getProjectDocumentCharter({
    String? workspacePath,
    String? draftId,
    String? jobId,
    bool includeRenderContent = true,
  }) async {
    detailCalls += 1;
    return ProjectDocumentCharterDetail.fromJson(<String, dynamic>{
      'workspace_path': workspacePath ?? '/workspace/clinica-norte',
      'workspace_name': 'Clinica Norte',
      'standard': 'project-charter-v1',
      'source': 'workspace_path',
      'evidence': <String, dynamic>{'workspacePath': workspacePath},
      'metadata': <String, dynamic>{
        'status': 'draft',
        'versions': <String, dynamic>{'draft': 'v0.1', 'delivered': null},
        'timestamps': <String, dynamic>{
          'updated_at': '2026-08-01T12:00:00Z',
        },
      },
      'brand': <String, dynamic>{},
      'source_summary': <String, dynamic>{
        'path': 'docs/project-management/acta/current/acta.md',
        'exists': true,
        'title': 'Acta de Proyecto',
        'size_bytes': 1200,
        'sha256': 'source-hash',
        'section_headings': <String>['Acta de Proyecto'],
        'excerpt': '# Acta de Proyecto\n\nProyecto: Clinica Norte',
      },
      'render': <String, dynamic>{
        'path': 'docs/project-management/acta/current/render.html',
        'exists': true,
        'size_bytes': 3200,
        'content':
            '<!doctype html><html><body><h1>Acta de Proyecto</h1><p>Proyecto: Clinica Norte</p></body></html>',
        'truncated': false,
      },
      'render_manifest': <String, dynamic>{
        'source_hash': 'source-hash',
        'render_hash': 'render-hash',
        'status': 'fresh',
      },
      'validation': _documentValidation(),
      'latest_release': null,
    });
  }

  @override
  Future<ProjectDocumentCharterValidationResponse>
      validateProjectDocumentCharter({
    String? workspacePath,
    String? draftId,
    String? jobId,
    bool clientExport = true,
  }) async {
    return ProjectDocumentCharterValidationResponse.fromJson(
      <String, dynamic>{
        'workspace_path': workspacePath ?? '/workspace/clinica-norte',
        'validation': _documentValidation(),
      },
    );
  }

  @override
  Future<ProjectDocumentCharterReleasesResponse>
      listProjectDocumentCharterReleases({
    String? workspacePath,
    String? draftId,
    String? jobId,
  }) async {
    return ProjectDocumentCharterReleasesResponse.fromJson(<String, dynamic>{
      'workspace_path': workspacePath ?? '/workspace/clinica-norte',
      'releases': const <Map<String, dynamic>>[],
    });
  }
}

Map<String, dynamic> _documentModule(
  String id, {
  bool loadByDefault = false,
  String status = 'dormant',
}) {
  return <String, dynamic>{
    'id': id,
    'title': id == 'charter' ? 'Project Charter' : id.toUpperCase(),
    'path': 'docs/project-management/$id/README.md',
    'exists': true,
    'status': status,
    'load_by_default': loadByDefault,
    'description': '$id context',
    'validation': id == 'charter'
        ? <String, dynamic>{'ok': true, 'blocking_count': 0}
        : null,
  };
}

Map<String, dynamic> _documentValidation() {
  return const <String, dynamic>{
    'ok': true,
    'generated_at': '2026-08-01T12:00:01Z',
    'blocking_count': 0,
    'issues': <Map<String, dynamic>>[],
  };
}

class _ChatScreenOverflowApiClient extends ApiClient {
  _ChatScreenOverflowApiClient(
    SessionDetail session, {
    List<SessionDetail> additionalSessions = const <SessionDetail>[],
    this.workspaces = const <Workspace>[],
    this.onUpdateAgentConfiguration,
    this.lastMessagePreviewBySession = const <String, String?>{},
    this.originRoleBySession = const <String, String>{},
  })  : _session = session,
        _sessions = <SessionDetail>[session, ...additionalSessions],
        super(baseUrl: 'http://localhost:8000');

  SessionDetail _session;
  final List<SessionDetail> _sessions;
  Future<SessionDetail> Function(
    String sessionId,
    AgentConfiguration configuration,
  )? onUpdateAgentConfiguration;
  final Map<String, String?> lastMessagePreviewBySession;
  final Map<String, String> originRoleBySession;
  final List<Workspace> workspaces;
  int domainFactoryStarts = 0;
  String? domainFactorySessionId;
  String? domainFactoryWorkspacePath;

  SessionDetail get session => _session;

  @override
  Future<List<ChatSessionSummary>> listSessions() async {
    return _sessions
        .map(
          (session) => ChatSessionSummary(
            id: session.id,
            title: session.title,
            archivedAt: session.archivedAt,
            workspacePath: session.workspacePath,
            workspaceName: session.workspaceName,
            agentProfileId: session.agentProfileId,
            agentProfileName: session.agentProfileName,
            agentProfileColor: session.agentProfileColor,
            agentConfiguration: session.agentConfiguration,
            conversationProduct: session.conversationProduct,
            topicDescription: session.topicDescription,
            lastMessagePreview:
                lastMessagePreviewBySession.containsKey(session.id)
                    ? lastMessagePreviewBySession[session.id]
                    : _defaultLastMessagePreview(session),
            lastMessageAt: _defaultLastMessageAt(session),
            createdAt: session.createdAt,
            updatedAt: session.updatedAt,
            activeAgentRunId: session.activeAgentRunId,
            originRole: originRoleBySession[session.id],
          ),
        )
        .toList(growable: false);
  }

  @override
  Future<SessionDetail> getSession(
    String sessionId, {
    String? before,
    int? limit,
    bool fullTranscript = false,
  }) async {
    return _sessions.firstWhere((session) => session.id == sessionId);
  }

  @override
  Future<List<Workspace>> listWorkspaces() async {
    return workspaces;
  }

  @override
  Future<List<AgentProfile>> listAgentProfiles() async {
    return const <AgentProfile>[];
  }

  @override
  Future<SessionDetail> updateAgentConfiguration(
    String sessionId, {
    required AgentConfiguration configuration,
  }) async {
    final override = onUpdateAgentConfiguration;
    if (override != null) {
      return override(sessionId, configuration);
    }
    return applyAgentConfiguration(configuration, sessionId: sessionId);
  }

  SessionDetail applyAgentConfiguration(
    AgentConfiguration configuration, {
    String? sessionId,
  }) {
    final targetSessionId = sessionId ?? _session.id;
    final currentSession = _sessions.firstWhere(
      (session) => session.id == targetSessionId,
    );
    final updatedSession = currentSession.copyWith(
      agentConfiguration: configuration,
      updatedAt: currentSession.updatedAt.add(const Duration(seconds: 1)),
    );
    final sessionIndex = _sessions.indexWhere(
      (session) => session.id == targetSessionId,
    );
    _sessions[sessionIndex] = updatedSession;
    if (_session.id == targetSessionId) {
      _session = updatedSession;
    }
    return updatedSession;
  }

  @override
  Future<DomainFactoryStart> startDomainFactoryMode(
    String sessionId, {
    String? workspacePath,
  }) async {
    domainFactoryStarts += 1;
    domainFactorySessionId = sessionId;
    domainFactoryWorkspacePath = workspacePath;
    final currentSession = _sessions.firstWhere(
      (session) => session.id == sessionId,
    );
    final updatedConfiguration = currentSession.agentConfiguration.copyWith(
      preset: AgentPreset.review,
      agents: currentSession.agentConfiguration.agents.map((agent) {
        switch (agent.agentId) {
          case AgentId.generator:
            return agent.copyWith(
              enabled: true,
              label: 'Domain Factory',
              maxTurns: 20,
            );
          case AgentId.reviewer:
            return agent.copyWith(
              enabled: true,
              label: 'Domain Reviewer',
              maxTurns: 20,
            );
          default:
            return agent.copyWith(enabled: false, maxTurns: 0);
        }
      }).toList(growable: false),
    );
    final updatedSession = currentSession.copyWith(
      agentConfiguration: updatedConfiguration,
      messages: <ChatMessage>[
        ...currentSession.messages,
        _message(
          id: 'domain-factory-start',
          text: 'Domain Factory mode is active for the current project.',
          agentId: AgentId.generator,
          agentType: AgentType.generator,
        ),
      ],
      updatedAt: currentSession.updatedAt.add(const Duration(seconds: 1)),
    );
    final sessionIndex = _sessions.indexWhere(
      (session) => session.id == sessionId,
    );
    _sessions[sessionIndex] = updatedSession;
    if (_session.id == sessionId) {
      _session = updatedSession;
    }
    return DomainFactoryStart(
      status: 'ready',
      session: updatedSession,
      firstMessageId: 'domain-factory-start',
      statePath: '.codex/factory/domain-factory-state.json',
      specRoot: 'specs/019-domain-factory-session-a',
    );
  }

  String? _defaultLastMessagePreview(SessionDetail session) {
    for (final message in session.messages.reversed) {
      final trimmed = message.text.trim();
      if (trimmed.isNotEmpty) {
        return trimmed;
      }
    }
    return null;
  }

  DateTime? _defaultLastMessageAt(SessionDetail session) {
    if (session.messages.isEmpty) {
      return null;
    }
    return session.messages.last.createdAt;
  }
}

SessionDetail _buildSession({
  String id = 'session-a',
  String title = 'Chat A',
  DateTime? archivedAt,
  String workspacePath = '/workspace/a',
  String workspaceName = 'Workspace A',
  DateTime? createdAt,
  DateTime? updatedAt,
  required List<ChatMessage> messages,
  AgentDisplayMode displayMode = AgentDisplayMode.showAll,
  ConversationProduct? conversationProduct,
  String? topicDescription,
  String agentProfileId = 'default',
  String agentProfileName = 'Generator',
  String agentProfileColor = '#55D6BE',
  bool turnSummariesEnabled = false,
  List<ChatTurnSummary> turnSummaries = const <ChatTurnSummary>[],
}) {
  final configuration = kDefaultAgentConfiguration.copyWith(
    preset: AgentPreset.review,
    displayMode: displayMode,
    agents: kDefaultAgentDefinitions.map((agent) {
      if (agent.agentId == AgentId.reviewer) {
        return agent.copyWith(
          enabled: true,
          label: 'Safety Reviewer',
          visibility: AgentVisibilityMode.visible,
          maxTurns: 1,
        );
      }
      if (agent.agentId == AgentId.summary) {
        return agent.copyWith(enabled: false, maxTurns: 0);
      }
      return agent;
    }).toList(),
  );

  final now = DateTime.utc(2026, 1, 1, 12);
  return SessionDetail(
    id: id,
    title: title,
    archivedAt: archivedAt,
    workspacePath: workspacePath,
    workspaceName: workspaceName,
    turnSummariesEnabled: turnSummariesEnabled,
    agentProfileId: agentProfileId,
    agentProfileName: agentProfileName,
    agentProfileColor: agentProfileColor,
    createdAt: createdAt ?? now,
    updatedAt: updatedAt ?? now,
    messages: messages,
    turnSummaries: turnSummaries,
    agentConfiguration: configuration,
    conversationProduct: conversationProduct,
    topicDescription: topicDescription,
    autoModeEnabled: true,
    autoMaxTurns: 1,
    activeAgentRunId: 'run-12345678',
    reviewerState: ReviewerLifecycleState.running,
    currentRun: const CurrentRunExecution(
      runId: 'run-12345678',
      state: CurrentRunStageState.running,
      isActive: true,
      stages: <CurrentRunStageExecution>[
        CurrentRunStageExecution(
          stage: CurrentRunStageId.generator,
          state: CurrentRunStageState.running,
          configured: true,
          attemptCount: 2,
          maxTurns: 3,
          latestActivity: 'Generator is still streaming output.',
        ),
        CurrentRunStageExecution(
          stage: CurrentRunStageId.reviewer,
          state: CurrentRunStageState.notScheduled,
          configured: true,
          maxTurns: 1,
        ),
        CurrentRunStageExecution(
          stage: CurrentRunStageId.summary,
          state: CurrentRunStageState.disabled,
          configured: false,
          maxTurns: 0,
        ),
      ],
    ),
    recentRuns: const <CurrentRunExecution>[
      CurrentRunExecution(
        runId: 'run-older',
        state: CurrentRunStageState.completed,
        isActive: false,
        stages: <CurrentRunStageExecution>[
          CurrentRunStageExecution(
            stage: CurrentRunStageId.generator,
            state: CurrentRunStageState.completed,
            configured: true,
            attemptCount: 1,
            maxTurns: 2,
          ),
          CurrentRunStageExecution(
            stage: CurrentRunStageId.reviewer,
            state: CurrentRunStageState.completed,
            configured: true,
            attemptCount: 1,
            maxTurns: 1,
          ),
          CurrentRunStageExecution(
            stage: CurrentRunStageId.summary,
            state: CurrentRunStageState.disabled,
            configured: false,
          ),
        ],
      ),
    ],
  );
}

SessionDetail _buildTallSession() {
  final now = DateTime.utc(2026, 1, 1, 12);
  final configuration = kDefaultAgentConfiguration.copyWith(
    preset: AgentPreset.review,
    agents: kDefaultAgentDefinitions.map((agent) {
      return switch (agent.agentId) {
        AgentId.generator => agent.copyWith(
            label: 'Primary Generator With Extended Delivery Stage',
          ),
        AgentId.reviewer => agent.copyWith(
            enabled: true,
            label: 'Safety Reviewer',
            visibility: AgentVisibilityMode.visible,
            maxTurns: 2,
          ),
        AgentId.summary => agent.copyWith(
            enabled: false,
            label: 'Summary Stage With Extended Visibility Label',
            maxTurns: 0,
          ),
        _ => agent,
      };
    }).toList(),
  );

  return SessionDetail(
    id: 'session-tall',
    title: 'Tall Chat',
    workspacePath: '/workspace/tall',
    workspaceName: 'Tall Workspace',
    agentProfileId: 'default',
    agentProfileName: 'Generator',
    agentProfileColor: '#55D6BE',
    createdAt: now,
    updatedAt: now,
    messages: <ChatMessage>[
      _message(
        id: 'user-tail',
        text: 'Tall run history prompt',
        isUser: true,
        authorType: ChatMessageAuthorType.human,
        agentId: AgentId.user,
        agentType: AgentType.human,
      ),
      _message(
        id: 'assistant-tail',
        text: 'Tail message',
      ),
    ],
    agentConfiguration: configuration,
    autoModeEnabled: true,
    autoMaxTurns: 2,
    activeAgentRunId: 'run-active',
    reviewerState: ReviewerLifecycleState.running,
    currentRun: _buildRun(
      runId: 'run-active',
      state: CurrentRunStageState.running,
      isActive: true,
      generatorState: CurrentRunStageState.running,
      reviewerState: CurrentRunStageState.notScheduled,
      summaryState: CurrentRunStageState.disabled,
      generatorAttempts: 2,
      generatorMaxTurns: 6,
      reviewerAttempts: 0,
      reviewerMaxTurns: 2,
      generatorActivity:
          'Generator is streaming a much longer progress narrative that wraps across multiple lines in a narrow viewport.',
      reviewerActivity:
          'Reviewer is queued after the generator finishes this expanded pipeline.',
    ),
    recentRuns: <CurrentRunExecution>[
      _buildRun(
        runId: 'run-0001',
        state: CurrentRunStageState.completed,
        isActive: false,
        generatorState: CurrentRunStageState.completed,
        reviewerState: CurrentRunStageState.completed,
        summaryState: CurrentRunStageState.disabled,
        generatorActivity:
            'Completed a large implementation pass with several validation steps and a long trailing note.',
        reviewerActivity:
            'Reviewer completed with an expanded safety review summary.',
      ),
      _buildRun(
        runId: 'run-0002',
        state: CurrentRunStageState.completed,
        isActive: false,
        generatorState: CurrentRunStageState.completed,
        reviewerState: CurrentRunStageState.completed,
        summaryState: CurrentRunStageState.disabled,
        generatorActivity:
            'Second completed run includes more verbose generator details for overflow coverage.',
        reviewerActivity:
            'Second reviewer pass also returns a long line of detail for wrapping coverage.',
      ),
      _buildRun(
        runId: 'run-0003',
        state: CurrentRunStageState.completed,
        isActive: false,
        generatorState: CurrentRunStageState.completed,
        reviewerState: CurrentRunStageState.completed,
        summaryState: CurrentRunStageState.disabled,
        generatorActivity:
            'Third completed run keeps the card growing well beyond the viewport height.',
        reviewerActivity:
            'Third reviewer result adds another wrapped block of status copy.',
      ),
      _buildRun(
        runId: 'run-0004',
        state: CurrentRunStageState.completed,
        isActive: false,
        generatorState: CurrentRunStageState.completed,
        reviewerState: CurrentRunStageState.completed,
        summaryState: CurrentRunStageState.disabled,
        generatorActivity:
            'Oldest run keeps the lower bound of the card reachable only by scrolling.',
        reviewerActivity:
            'Oldest reviewer summary remains visible after scrolling to the bottom and back up.',
      ),
    ],
  );
}

CurrentRunExecution _buildRun({
  required String runId,
  required CurrentRunStageState state,
  required bool isActive,
  required CurrentRunStageState generatorState,
  required CurrentRunStageState reviewerState,
  required CurrentRunStageState summaryState,
  int generatorAttempts = 1,
  int generatorMaxTurns = 2,
  int reviewerAttempts = 1,
  int reviewerMaxTurns = 1,
  String? generatorActivity,
  String? reviewerActivity,
}) {
  return CurrentRunExecution(
    runId: runId,
    state: state,
    isActive: isActive,
    stages: <CurrentRunStageExecution>[
      CurrentRunStageExecution(
        stage: CurrentRunStageId.generator,
        state: generatorState,
        configured: true,
        attemptCount: generatorAttempts,
        maxTurns: generatorMaxTurns,
        latestActivity: generatorActivity,
      ),
      CurrentRunStageExecution(
        stage: CurrentRunStageId.reviewer,
        state: reviewerState,
        configured: true,
        attemptCount: reviewerAttempts,
        maxTurns: reviewerMaxTurns,
        latestActivity: reviewerActivity,
      ),
      CurrentRunStageExecution(
        stage: CurrentRunStageId.summary,
        state: summaryState,
        configured: false,
        maxTurns: 0,
      ),
    ],
  );
}

ChatMessage _message({
  required String id,
  required String text,
  bool isUser = false,
  ChatMessageAuthorType authorType = ChatMessageAuthorType.assistant,
  AgentId agentId = AgentId.generator,
  AgentType agentType = AgentType.generator,
  AgentVisibilityMode visibility = AgentVisibilityMode.visible,
  DateTime? createdAt,
  DateTime? updatedAt,
}) {
  final now = DateTime.utc(2026, 1, 1, 12);
  return ChatMessage(
    id: id,
    text: text,
    isUser: isUser,
    authorType: authorType,
    agentId: agentId,
    agentType: agentType,
    visibility: visibility,
    status: ChatMessageStatus.completed,
    createdAt: createdAt ?? now,
    updatedAt: updatedAt ?? createdAt ?? now,
    runId: 'run-12345678',
  );
}
