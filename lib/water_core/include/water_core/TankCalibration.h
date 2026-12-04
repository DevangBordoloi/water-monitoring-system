#ifndef WATER_CORE_TANK_CALIBRATION_H
#define WATER_CORE_TANK_CALIBRATION_H

#include <cstdint>
#include "water_core/Config.h"

namespace water_core {

struct CalibrationResult {
    bool valid = false;
    float depthCm = 0.0f;
    float fillPercent = 0.0f;
    float volumeLiters = 0.0f;
    bool inDeadZone = false;
};

class TankCalibration {
public:
    // Validates geometry dimensions, finite values, and scale/depth bounds.
    static bool isValidGeometry(const TankGeometry& geom);

    // Converts measured sensor distance (or bottom-up depth) to depthCm, fillPercent, and volumeLiters.
    static CalibrationResult calculate(const TankGeometry& geom, float rawDistanceCm);

    // Pure volume helper (returns liters >= 0.0f; 0.0f on invalid geometry or non-finite input).
    static float calculateVolumeLiters(const TankGeometry& geom, float clampedDepthCm);
};

}  // namespace water_core

#endif  // WATER_CORE_TANK_CALIBRATION_H
