#include "water_core/TankCalibration.h"

#include <cmath>

namespace water_core {

namespace {

constexpr double kPi = 3.14159265358979323846;

double clampDouble(double value, double low, double high) {
    if (value < low) {
        return low;
    }
    if (value > high) {
        return high;
    }
    return value;
}

}  // namespace

bool TankCalibration::isValidGeometry(const TankGeometry& geom) {
    if (!std::isfinite(geom.diameterCm) ||
        !std::isfinite(geom.widthCm) ||
        !std::isfinite(geom.lengthCm) ||
        !std::isfinite(geom.maxDepthCm) ||
        !std::isfinite(geom.mountHeightCm) ||
        !std::isfinite(geom.deadZoneCm) ||
        !std::isfinite(geom.zeroOffsetMm) ||
        !std::isfinite(geom.scaleFactor)) {
        return false;
    }

    if (geom.mountHeightCm < 0.0f ||
        geom.deadZoneCm < 0.0f ||
        geom.maxDepthCm <= 0.0f ||
        geom.scaleFactor <= 0.0f) {
        return false;
    }

    switch (geom.shape) {
        case TankShape::CylinderVertical:
            return geom.diameterCm > 0.0f;
        case TankShape::Rectangular:
            return (geom.widthCm > 0.0f) && (geom.lengthCm > 0.0f);
        case TankShape::CylinderHorizontal:
            return (geom.diameterCm > 0.0f) &&
                   (geom.lengthCm > 0.0f) &&
                   (geom.maxDepthCm <= geom.diameterCm);
        default:
            return false;
    }
}

namespace {

double computeVolumeLitersDouble(const TankGeometry& geom, double h) {
    if (h <= 0.0) {
        return 0.0;
    }

    switch (geom.shape) {
        case TankShape::CylinderVertical: {
            const double r = 0.5 * static_cast<double>(geom.diameterCm);
            const double volCm3 = kPi * r * r * h;
            return volCm3 / 1000.0;
        }
        case TankShape::Rectangular: {
            const double volCm3 =
                static_cast<double>(geom.widthCm) *
                static_cast<double>(geom.lengthCm) *
                h;
            return volCm3 / 1000.0;
        }
        case TankShape::CylinderHorizontal: {
            const double r = 0.5 * static_cast<double>(geom.diameterCm);
            const double length = static_cast<double>(geom.lengthCm);
            double areaCm2 = 0.0;

            if (h <= 0.0) {
                areaCm2 = 0.0;
            } else if (h >= 2.0 * r) {
                areaCm2 = kPi * r * r;
            } else {
                const double ratio = h / r;
                if (ratio < 1e-3) {
                    areaCm2 = (4.0 / 3.0) * std::sqrt(2.0 * r) * h * std::sqrt(h) *
                              (1.0 - (3.0 / 20.0) * ratio -
                               (3.0 / 224.0) * ratio * ratio -
                               (1.0 / 384.0) * ratio * ratio * ratio);
                } else {
                    const double cosArg = clampDouble((r - h) / r, -1.0, 1.0);
                    double radicand = 2.0 * r * h - h * h;
                    if (radicand < 0.0) {
                        radicand = 0.0;
                    }
                    areaCm2 = r * r * std::acos(cosArg) - (r - h) * std::sqrt(radicand);
                }
                if (areaCm2 < 0.0) {
                    areaCm2 = 0.0;
                } else if (areaCm2 > kPi * r * r) {
                    areaCm2 = kPi * r * r;
                }
            }

            return (areaCm2 * length) / 1000.0;
        }
        default:
            return 0.0;
    }
}

}  // namespace

CalibrationResult TankCalibration::calculate(const TankGeometry& geom, float rawDistanceCm) {
    CalibrationResult result{};
    if (!std::isfinite(rawDistanceCm) || !isValidGeometry(geom)) {
        return result;
    }

    const double adjustedDistCm =
        static_cast<double>(rawDistanceCm) * static_cast<double>(geom.scaleFactor) +
        static_cast<double>(geom.zeroOffsetMm) * 0.1;

    const bool inDeadZone = (geom.deadZoneCm > 0.0f) &&
                            (adjustedDistCm < static_cast<double>(geom.deadZoneCm));

    double rawDepthCm = 0.0;
    if (geom.mountMode == SensorMountMode::TopDownDistance) {
        rawDepthCm = static_cast<double>(geom.mountHeightCm) - adjustedDistCm;
    } else {
        rawDepthCm = adjustedDistCm + static_cast<double>(geom.mountHeightCm);
    }

    const double maxDepth = static_cast<double>(geom.maxDepthCm);
    const double clampedDepth = clampDouble(rawDepthCm, 0.0, maxDepth);
    const double fillPct = clampDouble((clampedDepth / maxDepth) * 100.0, 0.0, 100.0);

    const float depthCm = static_cast<float>(clampedDepth);
    const float fillPercent = static_cast<float>(fillPct);
    const float volumeLiters = static_cast<float>(
        computeVolumeLitersDouble(geom, static_cast<double>(depthCm)));

    if (!std::isfinite(depthCm) ||
        !std::isfinite(fillPercent) ||
        !std::isfinite(volumeLiters)) {
        return CalibrationResult{};
    }

    result.valid = true;
    result.depthCm = depthCm;
    result.fillPercent = fillPercent;
    result.volumeLiters = volumeLiters;
    result.inDeadZone = inDeadZone;
    return result;
}

float TankCalibration::calculateVolumeLiters(const TankGeometry& geom, float clampedDepthCm) {
    if (!std::isfinite(clampedDepthCm) || !isValidGeometry(geom) || clampedDepthCm <= 0.0f) {
        return 0.0f;
    }

    const float volumeLiters = static_cast<float>(
        computeVolumeLitersDouble(geom, static_cast<double>(clampedDepthCm)));
    return std::isfinite(volumeLiters) ? volumeLiters : 0.0f;
}

}  // namespace water_core
