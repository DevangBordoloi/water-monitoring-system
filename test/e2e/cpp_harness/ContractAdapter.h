#pragma once

// Thin opaque-box contract adapter aligning E2E harness with
// lib/water_core/include/water_core/*.h and PROJECT.md § Interface Contracts.

#include "water_core/HalInterfaces.h"
#include "water_core/ITelemetryTransport.h"
#include "water_core/Config.h"
#include "water_core/UartWaterSensor.h"
#include "water_core/TankCalibration.h"
#include "water_core/Max17048Driver.h"
#include "water_core/AlertEvaluator.h"
#include "water_core/PowerSequencer.h"
#include "water_core/NodeRunner.h"

#ifdef E2E_INCLUDE_NODE_PROFILES
#include "node_profiles.h"
#endif

namespace e2e_contract {

using water_core::AlertEvaluator;
using water_core::AlertFlags;
using water_core::AlertThresholds;
using water_core::CalibrationResult;
using water_core::ChecksumMode;
using water_core::CycleResult;
using water_core::IClock;
using water_core::IGpioController;
using water_core::II2cBus;
using water_core::INetworkClient;
using water_core::IPowerSleepController;
using water_core::ITelemetryTransport;
using water_core::IUartPort;
using water_core::Max17048Driver;
using water_core::Max17048Reading;
using water_core::Max17048Status;
using water_core::NodeConfig;
using water_core::NodeId;
using water_core::NodeRunner;
using water_core::PowerSequencer;
using water_core::SensorMountMode;
using water_core::SensorReading;
using water_core::TankCalibration;
using water_core::TankGeometry;
using water_core::TankShape;
using water_core::TelemetryReading;
using water_core::UartProtocolConfig;
using water_core::UartWaterSensor;

} // namespace e2e_contract
