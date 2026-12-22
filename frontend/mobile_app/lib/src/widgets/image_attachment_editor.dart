import 'dart:async';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

class ImageEditorResult {
  const ImageEditorResult({required this.bytes, required this.fileName});

  final Uint8List? bytes;
  final String? fileName;
}

enum _ImageEditorMode { crop, draw }

enum _CropDragTarget { move, topLeft, topRight, bottomLeft, bottomRight }

class ImageEditorScreen extends StatefulWidget {
  const ImageEditorScreen({super.key, required this.imageBytes, required this.fileName});

  final Uint8List imageBytes;
  final String fileName;

  @override
  State<ImageEditorScreen> createState() => _ImageEditorScreenState();
}

class _ImageEditorScreenState extends State<ImageEditorScreen> {
  static const double _minCropSize = 0.08;
  static const List<Color> _palette = <Color>[
    Color(0xFFFF4D4F),
    Color(0xFFFFC857),
    Color(0xFF55D6BE),
    Color(0xFF66A8FF),
    Colors.white,
  ];

  ui.Image? _image;
  Object? _decodeError;
  _ImageEditorMode _mode = _ImageEditorMode.crop;
  Rect _cropRect = const Rect.fromLTWH(0, 0, 1, 1);
  Color _selectedColor = _palette.first;
  final List<_ImageAnnotationStroke> _strokes = <_ImageAnnotationStroke>[];
  _CropDragTarget? _cropDragTarget;
  Offset? _lastCropDragPoint;
  bool _isSaving = false;

  @override
  void initState() {
    super.initState();
    unawaited(_decodeImage());
  }

  Future<void> _decodeImage() async {
    try {
      final codec = await ui.instantiateImageCodec(widget.imageBytes);
      final frame = await codec.getNextFrame();
      if (!mounted) {
        return;
      }
      setState(() {
        _image = frame.image;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _decodeError = error;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final image = _image;
    return Scaffold(
      appBar: AppBar(
        title: Text(
          widget.fileName,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        actions: <Widget>[
          TextButton(
            onPressed: _isSaving
                ? null
                : () => Navigator.of(
                      context,
                    ).pop(
                        const ImageEditorResult(bytes: null, fileName: null)),
            child: const Text('Original'),
          ),
          TextButton(
            onPressed: _isSaving || image == null ? null : _saveEditedImage,
            child: _isSaving
                ? const SizedBox.square(
                    dimension: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Text('Done'),
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: <Widget>[
            Expanded(child: Center(child: _buildImageStage(image))),
            _buildTools(),
          ],
        ),
      ),
    );
  }

  Widget _buildImageStage(ui.Image? image) {
    if (_decodeError != null) {
      return Padding(
        padding: const EdgeInsets.all(24),
        child: Text('Could not open image: $_decodeError'),
      );
    }
    if (image == null) {
      return const CircularProgressIndicator();
    }

    return LayoutBuilder(
      builder: (context, constraints) {
        final imageAspect = image.width / image.height;
        var stageWidth = constraints.maxWidth;
        var stageHeight = stageWidth / imageAspect;
        if (stageHeight > constraints.maxHeight) {
          stageHeight = constraints.maxHeight;
          stageWidth = stageHeight * imageAspect;
        }
        final stageSize = Size(stageWidth, stageHeight);
        return SizedBox(
          width: stageWidth,
          height: stageHeight,
          child: GestureDetector(
            onPanStart: (details) =>
                _handlePanStart(details.localPosition, stageSize),
            onPanUpdate: (details) => _handlePanUpdate(
              details.localPosition,
              details.delta,
              stageSize,
            ),
            onPanEnd: (_) => _handlePanEnd(),
            child: CustomPaint(
              painter: _ImageEditorPainter(
                image: image,
                cropRect: _cropRect,
                strokes: _strokes,
                mode: _mode,
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildTools() {
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 16),
      decoration: const BoxDecoration(
        color: Color(0xFF141519),
        border: Border(top: BorderSide(color: Color(0xFF27292F))),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: SegmentedButton<_ImageEditorMode>(
                  segments: const <ButtonSegment<_ImageEditorMode>>[
                    ButtonSegment<_ImageEditorMode>(
                      value: _ImageEditorMode.crop,
                      icon: Icon(Icons.crop_rounded),
                      label: Text('Crop'),
                    ),
                    ButtonSegment<_ImageEditorMode>(
                      value: _ImageEditorMode.draw,
                      icon: Icon(Icons.brush_rounded),
                      label: Text('Draw'),
                    ),
                  ],
                  selected: <_ImageEditorMode>{_mode},
                  onSelectionChanged: (selection) {
                    setState(() {
                      _mode = selection.first;
                    });
                  },
                ),
              ),
              const SizedBox(width: 10),
              IconButton.filledTonal(
                onPressed: _resetEdits,
                tooltip: 'Reset edits',
                icon: const Icon(Icons.restart_alt_rounded),
              ),
            ],
          ),
          if (_mode == _ImageEditorMode.draw) ...<Widget>[
            const SizedBox(height: 12),
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: _palette.map((color) {
                final selected = color == _selectedColor;
                return Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 5),
                  child: InkResponse(
                    onTap: () {
                      setState(() {
                        _selectedColor = color;
                      });
                    },
                    radius: 22,
                    child: Container(
                      width: 34,
                      height: 34,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: color,
                        border: Border.all(
                          color: selected
                              ? const Color(0xFF55D6BE)
                              : const Color(0xFF53617F),
                          width: selected ? 3 : 1,
                        ),
                      ),
                    ),
                  ),
                );
              }).toList(growable: false),
            ),
          ],
        ],
      ),
    );
  }

  void _handlePanStart(Offset localPosition, Size stageSize) {
    if (_mode == _ImageEditorMode.draw) {
      setState(() {
        _strokes.add(
          _ImageAnnotationStroke(
            color: _selectedColor,
            strokeWidth: 5,
            points: <Offset>[_normalizePoint(localPosition, stageSize)],
          ),
        );
      });
      return;
    }

    _cropDragTarget = _resolveCropDragTarget(localPosition, stageSize);
    _lastCropDragPoint = localPosition;
  }

  void _handlePanUpdate(Offset localPosition, Offset delta, Size stageSize) {
    if (_mode == _ImageEditorMode.draw) {
      if (_strokes.isEmpty) {
        return;
      }
      setState(() {
        _strokes.last.points.add(_normalizePoint(localPosition, stageSize));
      });
      return;
    }

    final target = _cropDragTarget;
    final previous = _lastCropDragPoint;
    if (target == null || previous == null) {
      return;
    }
    final normalizedDelta = Offset(
      delta.dx / stageSize.width,
      delta.dy / stageSize.height,
    );
    setState(() {
      _cropRect = _updatedCropRect(target, normalizedDelta);
      _lastCropDragPoint = localPosition;
    });
  }

  void _handlePanEnd() {
    _cropDragTarget = null;
    _lastCropDragPoint = null;
  }

  _CropDragTarget _resolveCropDragTarget(Offset point, Size stageSize) {
    final crop = _cropRectForStage(stageSize);
    const handleRadius = 32.0;
    final corners = <_CropDragTarget, Offset>{
      _CropDragTarget.topLeft: crop.topLeft,
      _CropDragTarget.topRight: crop.topRight,
      _CropDragTarget.bottomLeft: crop.bottomLeft,
      _CropDragTarget.bottomRight: crop.bottomRight,
    };
    for (final entry in corners.entries) {
      if ((entry.value - point).distance <= handleRadius) {
        return entry.key;
      }
    }
    return _CropDragTarget.move;
  }

  Rect _updatedCropRect(_CropDragTarget target, Offset delta) {
    var left = _cropRect.left;
    var top = _cropRect.top;
    var right = _cropRect.right;
    var bottom = _cropRect.bottom;

    switch (target) {
      case _CropDragTarget.move:
        final width = _cropRect.width;
        final height = _cropRect.height;
        left = (left + delta.dx).clamp(0.0, 1.0 - width);
        top = (top + delta.dy).clamp(0.0, 1.0 - height);
        right = left + width;
        bottom = top + height;
        break;
      case _CropDragTarget.topLeft:
        left = (left + delta.dx).clamp(0.0, right - _minCropSize);
        top = (top + delta.dy).clamp(0.0, bottom - _minCropSize);
        break;
      case _CropDragTarget.topRight:
        right = (right + delta.dx).clamp(left + _minCropSize, 1.0);
        top = (top + delta.dy).clamp(0.0, bottom - _minCropSize);
        break;
      case _CropDragTarget.bottomLeft:
        left = (left + delta.dx).clamp(0.0, right - _minCropSize);
        bottom = (bottom + delta.dy).clamp(top + _minCropSize, 1.0);
        break;
      case _CropDragTarget.bottomRight:
        right = (right + delta.dx).clamp(left + _minCropSize, 1.0);
        bottom = (bottom + delta.dy).clamp(top + _minCropSize, 1.0);
        break;
    }

    return Rect.fromLTRB(left, top, right, bottom);
  }

  Offset _normalizePoint(Offset point, Size stageSize) {
    return Offset(
      (point.dx / stageSize.width).clamp(0.0, 1.0),
      (point.dy / stageSize.height).clamp(0.0, 1.0),
    );
  }

  Rect _cropRectForStage(Size stageSize) {
    return Rect.fromLTRB(
      _cropRect.left * stageSize.width,
      _cropRect.top * stageSize.height,
      _cropRect.right * stageSize.width,
      _cropRect.bottom * stageSize.height,
    );
  }

  void _resetEdits() {
    setState(() {
      _cropRect = const Rect.fromLTWH(0, 0, 1, 1);
      _strokes.clear();
      _mode = _ImageEditorMode.crop;
    });
  }

  Future<void> _saveEditedImage() async {
    final image = _image;
    if (image == null) {
      return;
    }
    setState(() {
      _isSaving = true;
    });
    try {
      final editedBytes = await _renderEditedImage(
        image: image,
        cropRect: _cropRect,
        strokes: _strokes,
      );
      if (!mounted) {
        return;
      }
      Navigator.of(context).pop(
        ImageEditorResult(
          bytes: editedBytes,
          fileName: _editedImageFileName(widget.fileName),
        ),
      );
    } catch (error) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not save image edit: $error')),
      );
      setState(() {
        _isSaving = false;
      });
    }
  }
}

class _ImageAnnotationStroke {
  _ImageAnnotationStroke({
    required this.color,
    required this.strokeWidth,
    required this.points,
  });

  final Color color;
  final double strokeWidth;
  final List<Offset> points;
}

class _ImageEditorPainter extends CustomPainter {
  const _ImageEditorPainter({
    required this.image,
    required this.cropRect,
    required this.strokes,
    required this.mode,
  });

  final ui.Image image;
  final Rect cropRect;
  final List<_ImageAnnotationStroke> strokes;
  final _ImageEditorMode mode;

  @override
  void paint(Canvas canvas, Size size) {
    final imagePaint = Paint()..filterQuality = FilterQuality.high;
    canvas.drawImageRect(
      image,
      Rect.fromLTWH(0, 0, image.width.toDouble(), image.height.toDouble()),
      Offset.zero & size,
      imagePaint,
    );
    for (final stroke in strokes) {
      _paintStroke(canvas, size, stroke);
    }
    _paintCropOverlay(canvas, size);
  }

  void _paintStroke(Canvas canvas, Size size, _ImageAnnotationStroke stroke) {
    if (stroke.points.isEmpty) {
      return;
    }
    final paint = Paint()
      ..color = stroke.color
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke.strokeWidth;
    final path = Path()
      ..moveTo(
        stroke.points.first.dx * size.width,
        stroke.points.first.dy * size.height,
      );
    for (final point in stroke.points.skip(1)) {
      path.lineTo(point.dx * size.width, point.dy * size.height);
    }
    canvas.drawPath(path, paint);
  }

  void _paintCropOverlay(Canvas canvas, Size size) {
    final crop = Rect.fromLTRB(
      cropRect.left * size.width,
      cropRect.top * size.height,
      cropRect.right * size.width,
      cropRect.bottom * size.height,
    );
    final overlayPath = Path()
      ..addRect(Offset.zero & size)
      ..addRect(crop)
      ..fillType = PathFillType.evenOdd;
    canvas.drawPath(
      overlayPath,
      Paint()..color = Colors.black.withValues(alpha: 0.46),
    );
    final borderPaint = Paint()
      ..color =
          mode == _ImageEditorMode.crop ? const Color(0xFF55D6BE) : Colors.white
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.2;
    canvas.drawRect(crop, borderPaint);
    final handlePaint = Paint()..color = const Color(0xFF55D6BE);
    for (final corner in <Offset>[
      crop.topLeft,
      crop.topRight,
      crop.bottomLeft,
      crop.bottomRight,
    ]) {
      canvas.drawCircle(corner, 6, handlePaint);
    }
  }

  @override
  bool shouldRepaint(covariant _ImageEditorPainter oldDelegate) {
    return true;
  }
}

Future<Uint8List> _renderEditedImage({
  required ui.Image image,
  required Rect cropRect,
  required List<_ImageAnnotationStroke> strokes,
}) async {
  final imageWidth = image.width.toDouble();
  final imageHeight = image.height.toDouble();
  final sourceRect = Rect.fromLTRB(
    (cropRect.left * imageWidth).roundToDouble(),
    (cropRect.top * imageHeight).roundToDouble(),
    (cropRect.right * imageWidth).roundToDouble(),
    (cropRect.bottom * imageHeight).roundToDouble(),
  );
  final outputWidth = math.max(1, sourceRect.width.round());
  final outputHeight = math.max(1, sourceRect.height.round());
  final outputRect = Rect.fromLTWH(
    0,
    0,
    outputWidth.toDouble(),
    outputHeight.toDouble(),
  );
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder);
  canvas.drawImageRect(
    image,
    sourceRect,
    outputRect,
    Paint()..filterQuality = FilterQuality.high,
  );
  canvas.clipRect(outputRect);
  for (final stroke in strokes) {
    _paintEditedStroke(
      canvas: canvas,
      stroke: stroke,
      imageSize: Size(imageWidth, imageHeight),
      sourceRect: sourceRect,
    );
  }
  final picture = recorder.endRecording();
  final outputImage = await picture.toImage(outputWidth, outputHeight);
  final byteData = await outputImage.toByteData(format: ui.ImageByteFormat.png);
  if (byteData == null) {
    throw StateError('PNG encoder returned no bytes.');
  }
  return byteData.buffer.asUint8List();
}

void _paintEditedStroke({
  required Canvas canvas,
  required _ImageAnnotationStroke stroke,
  required Size imageSize,
  required Rect sourceRect,
}) {
  if (stroke.points.isEmpty) {
    return;
  }
  final paint = Paint()
    ..color = stroke.color
    ..strokeCap = StrokeCap.round
    ..strokeJoin = StrokeJoin.round
    ..style = PaintingStyle.stroke
    ..strokeWidth =
        stroke.strokeWidth * (imageSize.shortestSide / 420).clamp(1.0, 5.0);
  final first = _editedStrokePoint(stroke.points.first, imageSize, sourceRect);
  final path = Path()..moveTo(first.dx, first.dy);
  for (final point in stroke.points.skip(1)) {
    final editedPoint = _editedStrokePoint(point, imageSize, sourceRect);
    path.lineTo(editedPoint.dx, editedPoint.dy);
  }
  canvas.drawPath(path, paint);
}

Offset _editedStrokePoint(Offset point, Size imageSize, Rect sourceRect) {
  return Offset(
    point.dx * imageSize.width - sourceRect.left,
    point.dy * imageSize.height - sourceRect.top,
  );
}

String _editedImageFileName(String fileName) {
  final trimmed = fileName.trim();
  if (trimmed.isEmpty) {
    return 'edited-image.png';
  }
  final dotIndex = trimmed.lastIndexOf('.');
  if (dotIndex <= 0) {
    return '$trimmed-edited.png';
  }
  return '${trimmed.substring(0, dotIndex)}-edited.png';
}

@visibleForTesting
Widget buildImageEditorForTest({
  required Uint8List imageBytes,
  required String fileName,
}) {
  return ImageEditorScreen(imageBytes: imageBytes, fileName: fileName);
}
