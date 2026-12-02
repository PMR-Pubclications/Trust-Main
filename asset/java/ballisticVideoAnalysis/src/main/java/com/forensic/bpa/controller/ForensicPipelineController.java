package com.forensic.bpa.controller;

import com.forensic.bpa.report.ReportPackagePublisher;
import com.forensic.bpa.service.BloodSpatterAnalyzer;
import com.forensic.bpa.spatial.Ray3D;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/forensics")
public class ForensicPipelineController {

    private final BloodSpatterAnalyzer analyzer;
    private final ReportPackagePublisher publisher;
    private final String reportServiceUrl;

    public ForensicPipelineController(
            BloodSpatterAnalyzer analyzer,
            ReportPackagePublisher publisher,
            @Value("${forensic.report-service-url:}") String reportServiceUrl
    ) {
        this.analyzer = analyzer;
        this.publisher = publisher;
        this.reportServiceUrl = reportServiceUrl;
    }

    @PostMapping("/process-and-push")
    public ResponseEntity<Map<String, Object>> processAndPushToReport(
            @RequestParam("caseId") String caseId,
            @RequestParam("file") MultipartFile file
    ) {
        if (file == null || file.isEmpty()) {
            return ResponseEntity.badRequest().body(Map.of(
                    "status", "ERROR",
                    "message", "A non-empty video file is required."
            ));
        }
        if (reportServiceUrl == null || reportServiceUrl.isBlank()) {
            return ResponseEntity.status(503).body(Map.of(
                    "status", "ERROR",
                    "message", "forensic.report-service-url (FORENSIC_REPORT_URL) is not configured."
            ));
        }
        File tempVideo = null;
        try {
            tempVideo = File.createTempFile("upload_vid_", ".mp4");
            file.transferTo(tempVideo);

            // Run video processing
            BloodSpatterAnalyzer.ForensicAnalysisResult result = analyzer.analyzeVideo(tempVideo);

            List<Ray3D> spatterRays = result.spatterRays();

            // Push payload to report package endpoint
            boolean success = publisher.pushToReportPackage(
                    caseId,
                    tempVideo,
                    spatterRays,
                    result,
                    reportServiceUrl
            );

            if (success) {
                return ResponseEntity.ok(Map.of(
                        "status", "SUCCESS",
                        "caseId", caseId,
                        "message", "Forensic video analysis successfully delivered to report package."
                ));
            } else {
                return ResponseEntity.internalServerError().body(Map.of(
                        "status", "ERROR",
                        "message", "Report package service rejected the payload."
                ));
            }

        } catch (Exception e) {
            return ResponseEntity.internalServerError().body(Map.of(
                    "status", "FAILURE",
                    "error", e.getMessage()
            ));
        } finally {
            if (tempVideo != null) {
                tempVideo.delete();
            }
        }
    }
}
