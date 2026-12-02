package com.forensic.bpa;

import com.forensic.bpa.model.DropletMetrics;
import com.forensic.bpa.service.BloodSpatterAnalyzer;
import com.forensic.bpa.spatial.Point3D;
import com.forensic.bpa.spatial.Ray3D;
import com.forensic.bpa.spatial.Trajectory3DSolver;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class BallisticsPipelineTest {

    @Test
    void solverFindsPointWhereRaysConverge() {
        Point3D target = new Point3D(1, 2, 3);
        List<Ray3D> rays = List.of(
                new Ray3D(new Point3D(0, 2, 3), new Point3D(1, 0, 0)),
                new Ray3D(new Point3D(1, 0, 3), new Point3D(0, 1, 0)),
                new Ray3D(new Point3D(1, 2, 0), new Point3D(0, 0, 1)));
        Point3D p = Trajectory3DSolver.computeAreaOfOrigin(rays);
        assertEquals(target.x(), p.x(), 1e-6);
        assertEquals(target.y(), p.y(), 1e-6);
        assertEquals(target.z(), p.z(), 1e-6);
    }

    @Test
    void analyzerDerivesNonZeroAreaOfOriginFromDroplets() {
        BloodSpatterAnalyzer analyzer = new BloodSpatterAnalyzer(100);
        List<DropletMetrics> droplets = List.of(
                new DropletMetrics(4, 8, 20, 100, 50),
                new DropletMetrics(5, 9, 75, 300, 220),
                new DropletMetrics(3, 7, 140, 180, 400));
        BloodSpatterAnalyzer.ForensicAnalysisResult result = analyzer.analyzeDroplets(droplets);
        assertEquals(3, result.dropletsAnalyzed());
        assertEquals(3, result.spatterRays().size());
        double mag = Math.abs(result.areaOfOrigin().x) + Math.abs(result.areaOfOrigin().y)
                + Math.abs(result.areaOfOrigin().z);
        assertTrue(mag > 0, "area of origin must be solved from the rays, not left at the origin");
        assertTrue(result.energyRegime().startsWith("HIGH_VELOCITY"));
    }

    @Test
    void emptyDropletsGiveInsufficientData() {
        BloodSpatterAnalyzer.ForensicAnalysisResult r = new BloodSpatterAnalyzer().analyzeDroplets(List.of());
        assertEquals("INSUFFICIENT_DATA", r.energyRegime());
        assertTrue(r.spatterRays().isEmpty());
    }
}
