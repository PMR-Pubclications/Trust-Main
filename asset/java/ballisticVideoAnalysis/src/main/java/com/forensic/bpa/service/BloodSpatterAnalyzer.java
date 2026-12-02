package com.forensic.bpa.service;

import com.forensic.bpa.model.DropletMetrics;
import com.forensic.bpa.model.Vector3D;
import com.forensic.bpa.spatial.Point3D;
import com.forensic.bpa.spatial.Ray3D;
import com.forensic.bpa.spatial.Trajectory3DSolver;
import org.bytedeco.javacpp.Loader;
import org.bytedeco.opencv.global.opencv_core;
import org.bytedeco.opencv.global.opencv_imgproc;
import org.bytedeco.opencv.opencv_core.*;
import org.bytedeco.javacv.FFmpegFrameGrabber;
import org.bytedeco.javacv.OpenCVFrameConverter;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

@Service
public class BloodSpatterAnalyzer {

    static {
        Loader.load(opencv_core.class);
    }

    private static final int MAX_RAYS = 500;

    private final double pixelsPerMeter;

    public BloodSpatterAnalyzer() {
        this(1000.0);
    }

    @Autowired
    public BloodSpatterAnalyzer(@Value("${forensic.pixels-per-meter:1000}") double pixelsPerMeter) {
        this.pixelsPerMeter = Double.isFinite(pixelsPerMeter) && pixelsPerMeter > 0 ? pixelsPerMeter : 1000.0;
    }

    public ForensicAnalysisResult analyzeVideo(File videoFile) throws Exception {
        if (videoFile == null || !videoFile.isFile()) {
            throw new IllegalArgumentException("A readable video file is required.");
        }
        FFmpegFrameGrabber grabber = new FFmpegFrameGrabber(videoFile);
        List<DropletMetrics> detectedDroplets = new ArrayList<>();
        boolean started = false;
        try {
            grabber.start();
            started = true;

            OpenCVFrameConverter.ToMat converter = new OpenCVFrameConverter.ToMat();
            org.bytedeco.javacv.Frame frame;
            int frameCount = 0;

            while ((frame = grabber.grabImage()) != null) {
                frameCount++;
                // Sample every Nth frame to optimize processing
                if (frameCount % 5 != 0) continue;

                Mat matFrame = converter.convert(frame);
                try {
                    if (matFrame == null || matFrame.empty()) continue;

                    List<DropletMetrics> frameDroplets = extractBloodstains(matFrame);
                    detectedDroplets.addAll(frameDroplets);
                } finally {
                    if (matFrame != null) {
                        matFrame.release();
                    }
                }
            }
        } finally {
            try {
                if (started) {
                    grabber.stop();
                }
            } finally {
                grabber.release();
            }
        }

        return analyzeDroplets(detectedDroplets);
    }

    /** Turns detected droplets into trajectory rays, solves their convergence point and classifies the regime. */
    public ForensicAnalysisResult analyzeDroplets(List<DropletMetrics> droplets) {
        List<Ray3D> rays = buildRays(droplets);
        Point3D origin = Trajectory3DSolver.computeAreaOfOrigin(rays);
        Vector3D areaOfOrigin = new Vector3D(origin.x(), origin.y(), origin.z());
        String energyRegime = classifyEnergyRegime(droplets);
        return new ForensicAnalysisResult(droplets.size(), areaOfOrigin, energyRegime, rays);
    }

    private List<Ray3D> buildRays(List<DropletMetrics> droplets) {
        List<Ray3D> rays = new ArrayList<>();
        int step = Math.max(1, droplets.size() / MAX_RAYS);
        for (int i = 0; i < droplets.size() && rays.size() < MAX_RAYS; i += step) {
            DropletMetrics d = droplets.get(i);
            Vector3D dir = d.getTrajectoryRay();
            Point3D anchor = new Point3D(d.getCenterX() / pixelsPerMeter, d.getCenterY() / pixelsPerMeter, 0);
            rays.add(new Ray3D(anchor, new Point3D(dir.x, dir.y, dir.z)));
        }
        return rays;
    }

    private List<DropletMetrics> extractBloodstains(Mat src) {
        List<DropletMetrics> droplets = new ArrayList<>();
        if (src == null || src.empty()) {
            return droplets;
        }

        Mat hsv = new Mat();
        Mat mask1 = new Mat();
        Mat mask2 = new Mat();
        Mat redMask = new Mat();
        Mat lowerRed1 = new Mat(1, 1, opencv_core.CV_8UC3, new Scalar(0, 70, 50, 0));
        Mat upperRed1 = new Mat(1, 1, opencv_core.CV_8UC3, new Scalar(10, 255, 255, 0));
        Mat lowerRed2 = new Mat(1, 1, opencv_core.CV_8UC3, new Scalar(170, 70, 50, 0));
        Mat upperRed2 = new Mat(1, 1, opencv_core.CV_8UC3, new Scalar(180, 255, 255, 0));
        MatVector contours = new MatVector();
        Mat hierarchy = new Mat();

        try {
            // Convert to HSV for red blood color segmentation
            opencv_imgproc.cvtColor(src, hsv, opencv_imgproc.COLOR_BGR2HSV);

            // Red hue spans two ranges in HSV space
            opencv_core.inRange(hsv, lowerRed1, upperRed1, mask1);
            opencv_core.inRange(hsv, lowerRed2, upperRed2, mask2);
            opencv_core.add(mask1, mask2, redMask);

            // Find stain contours
            opencv_imgproc.findContours(redMask, contours, hierarchy, opencv_imgproc.RETR_EXTERNAL, opencv_imgproc.CHAIN_APPROX_SIMPLE);

            for (long i = 0; i < contours.size(); i++) {
                Mat contour = contours.get(i);
                if (contour == null || contour.empty()) continue;
                double area = opencv_imgproc.contourArea(contour);

                // Filter out noise and massive pools (require single-droplet area thresholds)
                if (area > 5 && area < 1500 && contour.rows() >= 5) {
                    try {
                        RotatedRect ellipse = opencv_imgproc.fitEllipse(contour);
                        if (ellipse == null || ellipse.size() == null) continue;

                        double width = Math.min(ellipse.size().width(), ellipse.size().height());
                        double length = Math.max(ellipse.size().width(), ellipse.size().height());
                        double angle = ellipse.angle(); // Orientation angle
                        if (!Double.isFinite(width) || !Double.isFinite(length) || width <= 0 || length <= 0) {
                            continue;
                        }

                        DropletMetrics metrics = new DropletMetrics(
                                width, length, angle, ellipse.center().x(), ellipse.center().y());
                        droplets.add(metrics);
                    } catch (RuntimeException ignored) {
                        // Ignore contours that OpenCV cannot fit reliably.
                    }
                }
            }
        } finally {
            hsv.release();
            mask1.release();
            mask2.release();
            redMask.release();
            lowerRed1.release();
            upperRed1.release();
            lowerRed2.release();
            upperRed2.release();
            hierarchy.release();
            contours.close();
        }

        return droplets;
    }

    private String classifyEnergyRegime(List<DropletMetrics> droplets) {
        if (droplets == null || droplets.isEmpty()) return "INSUFFICIENT_DATA";

        double avgWidth = droplets.stream()
                .filter(java.util.Objects::nonNull)
                .mapToDouble(DropletMetrics::getWidth)
                .filter(Double::isFinite)
                .average().orElse(Double.NaN);
        if (!Double.isFinite(avgWidth)) return "INSUFFICIENT_DATA";

        // High-Velocity Impact Spatter (HVIS) typically yields micro-droplets (< 1mm)
        if (avgWidth < 15.0) { // Pixel threshold scaled to resolution
            return "HIGH_VELOCITY_IMPACT_SPATTER (Characteristic of Gunshot / Explosive Trauma)";
        } else if (avgWidth < 45.0) {
            return "MEDIUM_VELOCITY_IMPACT_SPATTER (Characteristic of Blunt Force / Cast-Off)";
        } else {
            return "LOW_VELOCITY_SPATTER (Passive Drip / Gravity Accumulation)";
        }
    }

    public record ForensicAnalysisResult(
            int dropletsAnalyzed, Vector3D areaOfOrigin, String energyRegime, List<Ray3D> spatterRays) {}
}
