// Standalone header purity probe: compiled ONLY with -I <SUT_ROOT>/lib/water_core/include.
// Must succeed with zero Arduino, WiFi, Wire, Blynk, or ESP-IDF headers.

#include "water_core/HalInterfaces.h"
#include "water_core/ITelemetryTransport.h"
#include "water_core/Config.h"
#include "water_core/UartWaterSensor.h"
#include "water_core/TankCalibration.h"
#include "water_core/Max17048Driver.h"
#include "water_core/AlertEvaluator.h"
#include "water_core/PowerSequencer.h"
#include "water_core/NodeRunner.h"

int water_e2e_purity_probe_anchor() {
    water_core::NodeConfig cfg{};
    return static_cast<int>(cfg.pins.sensorPowerEnPin);
}
