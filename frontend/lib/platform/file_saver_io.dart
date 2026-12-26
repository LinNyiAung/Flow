import 'dart:io';

import 'package:frontend/services/api_service.dart';
import 'package:path_provider/path_provider.dart';

/// Writes [report] to the app documents directory and returns its path.
Future<String?> saveReportFile(ReportFile report) async {
  final directory = await getApplicationDocumentsDirectory();
  final file = File('${directory.path}/${report.filename}');
  await file.writeAsBytes(report.bytes);
  return file.path;
}
