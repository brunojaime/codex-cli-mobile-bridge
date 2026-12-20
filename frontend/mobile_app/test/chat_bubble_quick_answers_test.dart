import 'package:codex_mobile_frontend/src/models/chat_message.dart';
import 'package:codex_mobile_frontend/src/widgets/chat_bubble.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('the chat never shows the role quick-answer line', (tester) async {
    final now = DateTime(2026, 12, 20);
    final message = ChatMessage(
      id: 'm1',
      text: '¿Lo mando a ejecutar?\n\n[[opciones: Sí, mandalo | No]]',
      isUser: false,
      authorType: ChatMessageAuthorType.assistant,
      status: ChatMessageStatus.completed,
      createdAt: now,
      updatedAt: now,
    );
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: ChatBubble(message: message, onLinkTap: (_) async {}))));
    await tester.pump();
    expect(find.textContaining('opciones', findRichText: true), findsNothing);
    expect(find.textContaining('¿Lo mando a ejecutar?', findRichText: true), findsWidgets);
  });
}
