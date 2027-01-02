import 'dart:convert';
import 'dart:io';

import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/services/localization_service.dart';

/// The website's privacy policy and "delete your account" pages say what the
/// app says, in both languages. After a change of the app's texts, write the
/// pages again with:
///
///     flutter test test/website_policy_pages_test.dart --dart-define=UPDATE_PAGES=true
const _update = bool.fromEnvironment('UPDATE_PAGES');

String _esc(String s) => const HtmlEscape(HtmlEscapeMode.element).convert(s);

/// Blank lines part paragraphs, lines that start with "•" are a list.
String _html(String text) {
  final out = StringBuffer();
  for (final block in text.split('\n\n')) {
    final lines = block.split('\n');
    final plain = <String>[], items = <String>[];
    for (final line in lines) {
      line.startsWith('• ') ? items.add(line.substring(2)) : plain.add(line);
    }
    if (plain.isNotEmpty) out.writeln('<p>${plain.map(_esc).join('<br>')}</p>');
    if (items.isNotEmpty) {
      out.writeln('<ul>${items.map((i) => '<li>${_esc(i)}</li>').join()}</ul>');
    }
  }
  return out
      .toString()
      .replaceAll('toepwarai@gmail.com', '<a href="mailto:toepwarai@gmail.com">toepwarai@gmail.com</a>');
}

String _section(String title, String body) => '<h2>${_esc(title)}</h2>\n${_html(body)}';

String _policy(AppLocalizations l) => [
  '<h1>${_esc(l.privacyPolicyTitle)}</h1>\n<p class="sub">${_esc(l.privacyPolicySubtitle)}</p>\n',
  _section(l.privacyIntroTitle, l.privacyIntroBody),
  _section(l.privacyInfoCollectTitle, l.privacyInfoCollectBody),
  _section(l.privacyUseInfoTitle, l.privacyUseInfoBody),
  _section(l.privacyDataSecurityTitle, l.privacyDataSecurityBody),
  _section(l.privacyDataSharingTitle, l.privacyDataSharingBody),
  _section(l.privacyAiProcessingTitle, l.privacyAiProcessingBody),
  _section(l.privacyYourRightsTitle, l.privacyYourRightsBody),
  _section(l.privacyDataRetentionTitle, l.privacyDataRetentionBody),
  _section(l.privacyChildrensTitle, l.privacyChildrensBody),
  _section(l.privacyIntlTransfersTitle, l.privacyIntlTransfersBody),
  _section(l.privacyChangesTitle, l.privacyChangesBody),
  _section(l.privacyContactTitle, l.privacyContactBody),
].join();

/// What only the delete page says; the rest are the texts of the app's own
/// delete dialog.
const _own = {
  'en': (
    title: 'Delete your Toe Pwar account',
    inApp: 'In the app',
    steps: [
      'Open the app or my.toepwar.app and sign in.',
      'Go to {settings}, then {profile}.',
      'Press {delete}, type your password and confirm.',
    ],
    byMail: "If you can't sign in",
    mail:
        'Write to toepwarai@gmail.com from the email address of your account and ask us to delete it. We will delete it within 30 days.',
    family: 'If you are in a family book, you leave it. The entries you added stay in that book.',
  ),
  'my': (
    title: 'သင့် Toe Pwar အကောင့်ကို ဖျက်ရန်',
    inApp: 'အက်ပ်ထဲတွင် ဖျက်ရန်',
    steps: [
      'အက်ပ် သို့မဟုတ် my.toepwar.app ကိုဖွင့်ပြီး အကောင့်ဝင်ပါ။',
      '{settings} သို့သွားပြီး {profile} ကို နှိပ်ပါ။',
      '{delete} ကိုနှိပ်ပြီး သင့်စကားဝှက်ကို ရိုက်ထည့်၍ အတည်ပြုပါ။',
    ],
    byMail: 'အကောင့်ဝင်၍ မရပါက',
    mail:
        'သင့်အကောင့်၏ အီးမေးလ်လိပ်စာမှ toepwarai@gmail.com သို့ စာပို့ပြီး အကောင့်ဖျက်ပေးရန် ပြောပါ။ ရက် ၃၀ အတွင်း ဖျက်ပေးပါမည်။',
    family: 'မိသားစုစာအုပ်တွင် ပါဝင်နေပါက ထိုစာအုပ်မှ ထွက်သွားမည်ဖြစ်ပြီး သင်ထည့်ထားသော စာရင်းများသည် ထိုစာအုပ်ထဲတွင် ကျန်ရှိနေမည်။',
  ),
};

String _deletePage(AppLocalizations l, String lang) {
  final own = _own[lang]!;
  String named(String step) => _esc(step)
      .replaceAll('{settings}', '<b>${_esc(l.settings)}</b>')
      .replaceAll('{profile}', '<b>${_esc(l.editProfile)}</b>')
      .replaceAll('{delete}', '<b>${_esc(l.deleteAccount)}</b>');
  final gone = [
    l.allYourTransactions,
    l.allYourFinancialGoals,
    l.allYourBudgets,
    l.allYourAiInsights,
    l.allYourChatHistory,
    l.yourAccountInformation,
  ];
  return '<h1>${_esc(own.title)}</h1>\n'
      '<h2>${_esc(own.inApp)}</h2>\n'
      '<ol>${own.steps.map((s) => '<li>${named(s)}</li>').join()}</ol>\n'
      '${_section(own.byMail, own.mail)}'
      '<h2>${_esc(l.willPermanentlyDelete)}</h2>\n'
      '<ul>${gone.map((g) => '<li>${_esc(g)}</li>').join()}</ul>\n'
      '<p>${_esc(own.family)}</p>\n'
      '<p><b>${_esc(l.actionCannotBeUndone)}</b></p>\n';
}

String _page({
  required String title,
  required String description,
  required String Function(AppLocalizations l, String lang) body,
}) {
  String article(String lang) =>
      '<article lang="$lang"${lang == 'en' ? '' : ' hidden'}>\n${body(AppLocalizations(Locale(lang)), lang)}</article>\n';
  return '''
<!doctype html>
<html lang="en">
<!-- Made from the app's texts by frontend/test/website_policy_pages_test.dart. Change them there, not here. -->
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${_esc(title)}</title>
<meta name="description" content="${_esc(description)}">
<meta name="theme-color" content="#0B6B54">
<link rel="icon" href="../favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="../apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;700;800&amp;family=Noto+Sans+Myanmar:wght@400;600;700&amp;display=swap">
<link rel="stylesheet" href="../legal.css">
</head>
<body>
<header>
<a class="home" href="../"><img src="../favicon.svg" width="36" height="36" alt=""> Toe Pwar</a>
<div class="langs" role="group" aria-label="Language">
<button type="button" data-lang="en" lang="en" aria-pressed="true">English</button>
<button type="button" data-lang="my" lang="my" aria-pressed="false">မြန်မာ</button>
</div>
</header>
<main>
${article('en')}${article('my')}</main>
<script src="../legal.js"></script>
</body>
</html>
''';
}

void main() {
  final pages = {
    '../landing/privacy/index.html': _page(
      title: 'Privacy policy · Toe Pwar',
      description: 'What Toe Pwar collects, what it is used for, and your rights.',
      body: (l, _) => _policy(l),
    ),
    '../landing/delete-account/index.html': _page(
      title: 'Delete your account · Toe Pwar',
      description: 'How to delete your Toe Pwar account and its data.',
      body: _deletePage,
    ),
  };

  for (final MapEntry(key: path, value: page) in pages.entries) {
    test('$path says what the app says', () {
      final file = File(path);
      if (_update) {
        file.parent.createSync(recursive: true);
        file.writeAsStringSync(page);
      }
      expect(
        file.readAsStringSync().replaceAll('\r\n', '\n'),
        page,
        reason: 'write the page again with --dart-define=UPDATE_PAGES=true',
      );
      expect(page, isNot(contains('{')), reason: 'a name was not filled in');
    });
  }
}
