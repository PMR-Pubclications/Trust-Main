package com.forensic.bpa.spatial;

public record Ray3D(Point3D anchor, Point3D direction) {
    public Ray3D {
        anchor = anchor == null ? new Point3D(0, 0, 0) : anchor;
        direction = direction == null ? new Point3D(0, 0, 0) : direction.normalize();
    }
}
