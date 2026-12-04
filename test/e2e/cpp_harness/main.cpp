#define E2E_INCLUDE_NODE_PROFILES 1
#include "ContractAdapter.h"
#include "E2eHalMocks.h"
#include "E2eCustomTransport.h"
#include "JsonEmit.h"

#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

namespace {

std::map<std::string, std::string> parseKvString(const std::string& kv) {
    std::map<std::string, std::string> m;
    std::stringstream ss(kv);
    std::string item;
    while (std::getline(ss, item, ';')) {
        if (item.empty()) continue;
        auto pos = item.find('=');
        if (pos == std::string::npos) continue;
        m[item.substr(0, pos)] = item.substr(pos + 1);
    }
    return m;
}

std::string getStr(const std::map<std::string, std::string>& kv, const std::string& k, const std::string& def) {
    auto it = kv.find(k);
    return (it != kv.end()) ? it->second : def;
}

int getInt(const std::map<std::string, std::string>& kv, const std::string& k, int def) {
    auto it = kv.find(k);
    if (it == kv.end() || it->second.empty()) return def;
    return std::stoi(it->second);
}

uint32_t getU32(const std::map<std::string, std::string>& kv, const std::string& k, uint32_t def) {
    auto it = kv.find(k);
    if (it == kv.end() || it->second.empty()) return def;
    return static_cast<uint32_t>(std::stoul(it->second, nullptr, 0));
}

float getFloat(const std::map<std::string, std::string>& kv, const std::string& k, float def) {
    auto it = kv.find(k);
    if (it == kv.end() || it->second.empty()) return def;
    return std::stof(it->second);
}

bool getBool(const std::map<std::string, std::string>& kv, const std::string& k, bool def) {
    auto it = kv.find(k);
    if (it == kv.end() || it->second.empty()) return def;
    const std::string& s = it->second;
    return (s == "1" || s == "true" || s == "TRUE" || s == "yes");
}

std::vector<uint8_t> parseHexBytes(const std::string& hex) {
    std::vector<uint8_t> out;
    std::string clean;
    for (char c : hex) {
        if ((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')) {
            clean.push_back(c);
        }
    }
    for (size_t i = 0; i + 1 < clean.size(); i += 2) {
        uint8_t b = static_cast<uint8_t>(std::stoul(clean.substr(i, 2), nullptr, 16));
        out.push_back(b);
    }
    return out;
}

std::vector<uint8_t> parseCsvRegs(const std::string& s) {
    std::vector<uint8_t> out;
    std::stringstream ss(s);
    std::string item;
    while (std::getline(ss, item, ',')) {
        if (item.empty()) continue;
        out.push_back(static_cast<uint8_t>(std::stoul(item, nullptr, 0)));
    }
    return out;
}

e2e_contract::ChecksumMode parseChecksumMode(const std::string& s) {
    if (s == "xor" || s == "XOR") return e2e_contract::ChecksumMode::Xor;
    if (s == "none" || s == "NONE") return e2e_contract::ChecksumMode::None;
    return e2e_contract::ChecksumMode::Sum8;
}

e2e_contract::TankShape parseTankShape(const std::string& s) {
    if (s == "rect" || s == "RECTANGULAR") return e2e_contract::TankShape::Rectangular;
    return e2e_contract::TankShape::CylinderVertical;
}

std::string nodeIdStr(e2e_contract::NodeId id) {
    return (id == e2e_contract::NodeId::Courtyard) ? "courtyard" : "roof";
}

struct SequenceChecks {
    bool holdReleasedBeforeU3On = false;
    bool uartIsolatedBeforeU3Off = false;
    bool holdEnabledBeforeSleep = false;
    bool uartIsolatedBeforeWifiConnect = false;
};

SequenceChecks analyzeSequence(const std::vector<e2e_mocks::E2eEvent>& events, uint8_t pwrPin = 5) {
    SequenceChecks chk{};
    int64_t seqGlobalHoldDis = -1;
    int64_t seqPinHoldDis = -1;
    int64_t seqU3On = -1;
    int64_t seqUartEnd = -1;
    int64_t seqGpio0Iso = -1;
    int64_t seqGpio1Iso = -1;
    int64_t seqU3Off = -1;
    int64_t seqPinHoldEn = -1;
    int64_t seqGlobalHoldEn = -1;
    int64_t seqSleep = -1;
    int64_t seqNetConnect = -1;

    for (const auto& ev : events) {
        if (ev.actor == "gpio" && ev.op == "setGlobalDeepSleepHold" && ev.arg1 == 0 && seqGlobalHoldDis < 0) {
            seqGlobalHoldDis = static_cast<int64_t>(ev.seq);
        }
        if (ev.actor == "gpio" && ev.op == "setDeepSleepHold" && ev.arg1 == pwrPin && ev.arg2 == 0 && seqPinHoldDis < 0) {
            seqPinHoldDis = static_cast<int64_t>(ev.seq);
        }
        if (ev.actor == "gpio" && (ev.op == "write" || ev.op == "configureOutput") &&
            ev.arg1 == pwrPin && ev.arg2 == 0 && seqU3On < 0) {
            seqU3On = static_cast<int64_t>(ev.seq);
        }
        if (ev.actor == "uart" && ev.op == "end" && seqU3On >= 0 && seqUartEnd < 0) {
            seqUartEnd = static_cast<int64_t>(ev.seq);
        }
        if (ev.actor == "gpio" && (ev.op == "configureInputHighZ" || (ev.op == "write" && ev.arg2 == 0)) && seqU3On >= 0) {
            if (ev.arg1 == 0 && seqGpio0Iso < 0) seqGpio0Iso = static_cast<int64_t>(ev.seq);
            if (ev.arg1 == 1 && seqGpio1Iso < 0) seqGpio1Iso = static_cast<int64_t>(ev.seq);
        }
        if (ev.actor == "gpio" && ev.op == "write" && ev.arg1 == pwrPin && ev.arg2 == 1) {
            if (seqU3On >= 0 && seqU3Off < 0 && static_cast<int64_t>(ev.seq) > seqU3On) {
                seqU3Off = static_cast<int64_t>(ev.seq);
            }
        }
        if (ev.actor == "gpio" && ev.op == "setDeepSleepHold" && ev.arg1 == pwrPin && ev.arg2 == 1) {
            seqPinHoldEn = static_cast<int64_t>(ev.seq);
        }
        if (ev.actor == "gpio" && ev.op == "setGlobalDeepSleepHold" && ev.arg1 == 1) {
            seqGlobalHoldEn = static_cast<int64_t>(ev.seq);
        }
        if (ev.actor == "net" && (ev.op == "connect_ok" || ev.op == "connect_fail") && seqNetConnect < 0) {
            seqNetConnect = static_cast<int64_t>(ev.seq);
        }
        if (ev.actor == "sleep" && ev.op == "enterDeepSleep" && seqSleep < 0) {
            seqSleep = static_cast<int64_t>(ev.seq);
        }
    }

    chk.holdReleasedBeforeU3On =
        (seqGlobalHoldDis > 0 && seqPinHoldDis > 0 && seqU3On > seqGlobalHoldDis && seqU3On > seqPinHoldDis);
    chk.uartIsolatedBeforeU3Off =
        (seqUartEnd > 0 && seqGpio0Iso > 0 && seqGpio1Iso > 0 && seqU3Off > seqUartEnd &&
         seqU3Off > seqGpio0Iso && seqU3Off > seqGpio1Iso);
    chk.holdEnabledBeforeSleep =
        (seqU3Off > 0 && seqPinHoldEn > seqU3Off && seqGlobalHoldEn > seqU3Off &&
         seqSleep > seqPinHoldEn && seqSleep > seqGlobalHoldEn);
    chk.uartIsolatedBeforeWifiConnect =
        (seqNetConnect < 0) || (chk.uartIsolatedBeforeU3Off && seqU3Off < seqNetConnect);
    return chk;
}

e2e_contract::NodeConfig buildNodeConfig(const std::map<std::string, std::string>& kv) {
    const std::string prof = getStr(kv, "profile", "custom");
    e2e_contract::NodeConfig cfg{};
    if (prof == "roof") {
        cfg = node_profiles::makeRoofProfile();
    } else if (prof == "courtyard") {
        cfg = node_profiles::makeCourtyardProfile();
    }
    if (kv.count("warm_up_ms")) cfg.uart.warmUpMs = getU32(kv, "warm_up_ms", cfg.uart.warmUpMs);
    if (kv.count("wifi_timeout_ms")) cfg.wifiConnectTimeoutMs = getU32(kv, "wifi_timeout_ms", cfg.wifiConnectTimeoutMs);
    if (kv.count("tx_timeout_ms")) cfg.publishTimeoutMs = getU32(kv, "tx_timeout_ms", cfg.publishTimeoutMs);
    if (kv.count("normal_sleep_s")) cfg.normalSleepSeconds = getU32(kv, "normal_sleep_s", cfg.normalSleepSeconds);
    if (kv.count("low_batt_sleep_s")) cfg.lowBatterySleepSeconds = getU32(kv, "low_batt_sleep_s", cfg.lowBatterySleepSeconds);
    if (kv.count("low_batt_sleep_pct")) cfg.lowBatterySleepThresholdPct = getFloat(kv, "low_batt_sleep_pct", cfg.lowBatterySleepThresholdPct);
    if (kv.count("baud")) cfg.uart.baudRate = getU32(kv, "baud", cfg.uart.baudRate);
    if (kv.count("frame_len")) cfg.uart.frameLength = static_cast<size_t>(getInt(kv, "frame_len", static_cast<int>(cfg.uart.frameLength)));
    if (kv.count("header_hex")) cfg.uart.headerByte0 = static_cast<uint8_t>(getU32(kv, "header_hex", cfg.uart.headerByte0));
    if (kv.count("checksum_mode")) cfg.uart.checksumMode = parseChecksumMode(getStr(kv, "checksum_mode", "sum8"));
    if (kv.count("timeout_ms")) {
        uint32_t t = getU32(kv, "timeout_ms", cfg.uart.frameTimeoutMs);
        cfg.uart.byteTimeoutMs = t;
        cfg.uart.frameTimeoutMs = t;
        cfg.uart.totalAcquisitionTimeoutMs = t * 4U;
    }
    if (kv.count("sample_count")) {
        size_t sc = static_cast<size_t>(getInt(kv, "sample_count", static_cast<int>(cfg.uart.sampleCount)));
        cfg.uart.sampleCount = sc;
        cfg.uart.minValidSamples = std::min(cfg.uart.minValidSamples, sc);
    }
    if (kv.count("max_valid_mm")) {
        cfg.uart.maxValidDistanceCm = getFloat(kv, "max_valid_mm", 5000.0f) * 0.1f;
    }
    if (kv.count("outlier_threshold_cm")) {
        cfg.uart.outlierThresholdCm = getFloat(kv, "outlier_threshold_cm", cfg.uart.outlierThresholdCm);
    }
    if (kv.count("shape")) cfg.tank.shape = parseTankShape(getStr(kv, "shape", "cyl_vert"));
    if (kv.count("mount_mode")) {
        cfg.tank.mountMode = (getStr(kv, "mount_mode", "top_down") == "submersible")
                                 ? e2e_contract::SensorMountMode::SubmersibleBottom
                                 : e2e_contract::SensorMountMode::TopDownDistance;
    } else if (prof == "custom" && kv.count("mount_height_cm")) {
        cfg.tank.mountMode = e2e_contract::SensorMountMode::TopDownDistance;
    }
    if (kv.count("diameter_cm")) cfg.tank.diameterCm = getFloat(kv, "diameter_cm", cfg.tank.diameterCm);
    if (kv.count("length_cm")) cfg.tank.lengthCm = getFloat(kv, "length_cm", cfg.tank.lengthCm);
    if (kv.count("width_cm")) cfg.tank.widthCm = getFloat(kv, "width_cm", cfg.tank.widthCm);
    if (kv.count("max_depth_cm")) cfg.tank.maxDepthCm = getFloat(kv, "max_depth_cm", cfg.tank.maxDepthCm);
    if (kv.count("mount_height_cm")) cfg.tank.mountHeightCm = getFloat(kv, "mount_height_cm", cfg.tank.mountHeightCm);
    if (kv.count("zero_offset_mm")) cfg.tank.zeroOffsetMm = getFloat(kv, "zero_offset_mm", cfg.tank.zeroOffsetMm);
    if (kv.count("scale_factor")) cfg.tank.scaleFactor = getFloat(kv, "scale_factor", cfg.tank.scaleFactor);
    if (kv.count("low_water_pct")) cfg.alerts.lowWaterPct = getFloat(kv, "low_water_pct", cfg.alerts.lowWaterPct);
    if (kv.count("tank_full_pct")) cfg.alerts.tankFullPct = getFloat(kv, "tank_full_pct", cfg.alerts.tankFullPct);
    if (kv.count("low_batt_pct")) cfg.alerts.lowBatteryPct = getFloat(kv, "low_batt_pct", cfg.alerts.lowBatteryPct);
    return cfg;
}

int cmdUartParse(const std::map<std::string, std::string>& kv) {
    e2e_mocks::EventLog log;
    e2e_mocks::E2eClock clock(log);
    e2e_mocks::E2eUartPort uart(log, clock);

    auto cfg = buildNodeConfig(kv);
    uart.setStream(parseHexBytes(getStr(kv, "frames_hex", "")), getU32(kv, "stall_ms", 0));
    uart.begin(cfg.uart.baudRate, cfg.pins.uartRxPin, cfg.pins.uartTxPin);

    e2e_contract::UartWaterSensor sensor(cfg.uart, uart, clock);
    auto res = sensor.readReading();

    std::cout << "{\"ok\":" << e2e_json::fmtBool(res.valid)
              << ",\"faultMask\":" << res.statusMask
              << ",\"medianMm\":" << e2e_json::fmtFloat(res.distanceCm * 10.0f)
              << ",\"validSamples\":" << static_cast<int>(res.validFrames)
              << ",\"retainedSamples\":" << static_cast<int>(res.retainedSamples)
              << ",\"baudUsed\":" << uart.baudUsed()
              << ",\"rxPin\":" << static_cast<int>(uart.rxPinUsed())
              << ",\"txPin\":" << static_cast<int>(uart.txPinUsed())
              << ",\"events\":" << e2e_json::emitEventsArray(log.events)
              << "}\n";
    return 0;
}

int cmdTankCalc(const std::map<std::string, std::string>& kv) {
    auto cfg = buildNodeConfig(kv);
    const float rawCm = getFloat(kv, "raw_mm", 0.0f) * 0.1f;
    auto res = e2e_contract::TankCalibration::calculate(cfg.tank, rawCm);

    std::cout << "{\"valid\":" << e2e_json::fmtBool(res.valid)
              << ",\"depthCm\":" << e2e_json::fmtFloat(res.depthCm)
              << ",\"fillPercent\":" << e2e_json::fmtFloat(res.fillPercent)
              << ",\"volumeLiters\":" << e2e_json::fmtFloat(res.volumeLiters)
              << "}\n";
    return 0;
}

int cmdMax17048(const std::map<std::string, std::string>& kv) {
    e2e_mocks::EventLog log;
    e2e_mocks::E2eClock clock(log);
    e2e_mocks::E2eI2cBus bus(log, clock);

    const uint8_t addr = static_cast<uint8_t>(getU32(kv, "addr", 0x36));
    bus.setReg16(addr, 0x02, static_cast<uint16_t>(getU32(kv, "vcell_hex", 0xD200)));
    bus.setReg16(addr, 0x04, static_cast<uint16_t>(getU32(kv, "soc_hex", 0x5580)));
    bus.setReg16(addr, 0x08, static_cast<uint16_t>(getU32(kv, "version_hex", 0x0012)));
    bus.setReg16(addr, 0x0C, static_cast<uint16_t>(getU32(kv, "config_hex", 0x971C)));

    for (uint8_t r : parseCsvRegs(getStr(kv, "nack_read_regs", ""))) {
        bus.injectReadNackReg(r);
    }
    for (uint8_t r : parseCsvRegs(getStr(kv, "nack_write_regs", ""))) {
        bus.injectWriteNackReg(r);
    }
    if (getBool(kv, "nack_all_reads", false)) bus.injectReadNackAll(true);
    if (getBool(kv, "nack_all_writes", false)) bus.injectWriteNackAll(true);

    e2e_contract::Max17048Driver drv(bus, addr);
    bool alertWriteOk = true;
    if (kv.count("alert_pct")) {
        alertWriteOk = (drv.setAlertThresholdPct(static_cast<uint8_t>(getInt(kv, "alert_pct", 20))) == e2e_contract::Max17048Status::Ok);
    }
    auto rd = drv.read();
    const bool i2cFault = (!rd.valid && rd.status != e2e_contract::Max17048Status::VoltageOutOfRange) || !alertWriteOk;

    std::ostringstream cfgHex;
    if (bus.hasWritten(0x0C)) {
        cfgHex << "0x" << std::hex << std::uppercase << std::setw(4) << std::setfill('0') << bus.writtenVal(0x0C);
    }

    std::cout << "{\"ok\":" << e2e_json::fmtBool(rd.valid && alertWriteOk)
              << ",\"i2cFault\":" << e2e_json::fmtBool(i2cFault)
              << ",\"alertWriteOk\":" << e2e_json::fmtBool(alertWriteOk)
              << ",\"addrUsed\":" << static_cast<int>(bus.lastAddrUsed())
              << ",\"batteryVolts\":" << e2e_json::fmtFloat(rd.volts)
              << ",\"batterySocPct\":" << e2e_json::fmtFloat(rd.socPercent)
              << ",\"version\":" << rd.version
              << ",\"writtenConfigHex\":\"" << cfgHex.str() << "\""
              << ",\"events\":" << e2e_json::emitEventsArray(log.events)
              << "}\n";
    return 0;
}

int cmdAlerts(const std::map<std::string, std::string>& kv) {
    auto cfg = buildNodeConfig(kv);
    e2e_contract::TelemetryReading rd{};
    rd.fillPercent = getFloat(kv, "fill_pct", 50.0f);
    rd.waterReadingValid = !getBool(kv, "sensor_fault", false);
    rd.batterySocPct = getFloat(kv, "batt_soc_pct", 80.0f);
    rd.batteryVolts = getFloat(kv, "batt_volts", 3.9f);
    rd.batteryReadingValid = true;
    rd.sensorStatusMask = getBool(kv, "sensor_fault", false) ? 1U : 0U;

    auto fl = e2e_contract::AlertEvaluator::evaluate(rd, cfg.alerts);
    std::cout << "{\"lowWater\":" << e2e_json::fmtBool(fl.lowWater)
              << ",\"tankFull\":" << e2e_json::fmtBool(fl.tankFull)
              << ",\"lowBattery\":" << e2e_json::fmtBool(fl.lowBattery)
              << ",\"sensorFault\":" << e2e_json::fmtBool(fl.sensorFault)
              << "}\n";
    return 0;
}

int cmdPowerSeq(const std::map<std::string, std::string>& kv) {
    e2e_mocks::EventLog log;
    e2e_mocks::E2eClock clock(log);
    e2e_mocks::E2eGpioController gpio(log, clock);
    e2e_mocks::E2eUartPort uart(log, clock);
    e2e_mocks::E2eNetworkClient net(log, clock);
    e2e_mocks::E2ePowerSleepController sleepCtrl(log, clock, gpio, uart, net);

    auto cfg = buildNodeConfig(kv);
    e2e_contract::PowerSequencer seq(cfg, gpio, uart, clock, sleepCtrl);

    seq.releaseWakeHold();
    seq.powerOnSensor();
    const bool simFault = getBool(kv, "simulate_sensor_fault", false);
    if (!simFault) {
        uart.setStream(parseHexBytes(getStr(kv, "frames_hex", "FF03E8EA")));
        e2e_contract::UartWaterSensor sensor(cfg.uart, uart, clock);
        (void)sensor.readReading();
    }
    seq.isolateAndPowerOffSensor();
    const uint64_t sleepUs = seq.computeSleepDurationUs(getFloat(kv, "soc_pct", 70.0f), true, simFault);
    seq.enterDeepSleep(sleepUs);

    auto chk = analyzeSequence(log.events, cfg.pins.sensorPowerEnPin);
    const auto& snap = sleepCtrl.snapshot();

    std::cout << "{\"enteredDeepSleep\":" << e2e_json::fmtBool(snap.enteredDeepSleep)
              << ",\"sleepDurationUs\":" << snap.sleepDurationUs
              << ",\"holdReleasedBeforeU3On\":" << e2e_json::fmtBool(chk.holdReleasedBeforeU3On)
              << ",\"uartIsolatedBeforeU3Off\":" << e2e_json::fmtBool(chk.uartIsolatedBeforeU3Off)
              << ",\"holdEnabledBeforeSleep\":" << e2e_json::fmtBool(chk.holdEnabledBeforeSleep)
              << ",\"touchedPins\":[";
    bool first = true;
    for (uint8_t p : gpio.touchedPins()) {
        if (!first) std::cout << ",";
        std::cout << static_cast<int>(p);
        first = false;
    }
    std::cout << "],\"events\":" << e2e_json::emitEventsArray(log.events) << "}\n";
    return 0;
}

std::string emitWakeCycleResult(const e2e_contract::NodeConfig& cfg,
                                const e2e_contract::CycleResult& rep,
                                const e2e_mocks::EventLog& log,
                                const e2e_mocks::E2eClock& clock,
                                const e2e_mocks::E2eGpioController& gpio,
                                const e2e_mocks::E2eNetworkClient& net,
                                const e2e_mocks::E2eWebAppTransport& tx,
                                const e2e_mocks::E2ePowerSleepController& sleepCtrl) {
    auto chk = analyzeSequence(log.events, cfg.pins.sensorPowerEnPin);
    const auto& snap = sleepCtrl.snapshot();

    std::ostringstream oss;
    oss << "{\"nodeId\":\"" << nodeIdStr(cfg.nodeId) << "\""
        << ",\"wifiConnected\":" << e2e_json::fmtBool(rep.wifiConnected)
        << ",\"published\":" << e2e_json::fmtBool(rep.telemetryPublished)
        << ",\"reading\":{"
        << "\"depthCm\":" << e2e_json::fmtFloat(rep.calibration.depthCm)
        << ",\"fillPercent\":" << e2e_json::fmtFloat(rep.calibration.fillPercent)
        << ",\"volumeLiters\":" << e2e_json::fmtFloat(rep.calibration.volumeLiters)
        << ",\"batteryVolts\":" << e2e_json::fmtFloat(rep.batteryVolts)
        << ",\"batterySocPct\":" << e2e_json::fmtFloat(rep.batterySocPct)
        << ",\"rssiDbm\":" << rep.rssiDbm
        << ",\"sensorStatusMask\":" << (tx.publishCalls() > 0 ? tx.lastReading().sensorStatusMask : rep.sensor.statusMask)
        << ",\"batteryValid\":" << e2e_json::fmtBool(rep.batteryValid)
        << ",\"resetReason\":" << static_cast<int>(rep.resetReason)
        << "}"
        << ",\"alerts\":{"
        << "\"lowWater\":" << e2e_json::fmtBool(rep.alerts.lowWater)
        << ",\"tankFull\":" << e2e_json::fmtBool(rep.alerts.tankFull)
        << ",\"lowBattery\":" << e2e_json::fmtBool(rep.alerts.lowBattery)
        << ",\"sensorFault\":" << e2e_json::fmtBool(rep.alerts.sensorFault)
        << "}"
        << ",\"timing\":{"
        << "\"totalActiveMs\":" << clock.now()
        << ",\"wifiRequestedTimeoutMs\":" << net.lastRequestedTimeoutMs()
        << ",\"wifiActualConnectMs\":" << net.actualConnectMs()
        << ",\"txRequestedTimeoutMs\":" << tx.lastRequestedTimeoutMs()
        << "}"
        << ",\"transport\":{"
        << "\"tag\":\"" << e2e_json::escape(tx.tag()) << "\""
        << ",\"connectCalls\":" << tx.connectCalls()
        << ",\"publishCalls\":" << tx.publishCalls()
        << ",\"disconnectCalls\":" << tx.disconnectCalls()
        << ",\"lastPublishedDepthCm\":" << e2e_json::fmtFloat(tx.lastReading().depthCm)
        << ",\"lastPublishedFillPct\":" << e2e_json::fmtFloat(tx.lastReading().fillPercent)
        << ",\"lastPublishedVolumeLiters\":" << e2e_json::fmtFloat(tx.lastReading().volumeLiters)
        << ",\"lastPublishedBatteryVolts\":" << e2e_json::fmtFloat(tx.lastReading().batteryVolts)
        << ",\"lastPublishedBatterySocPct\":" << e2e_json::fmtFloat(tx.lastReading().batterySocPct)
        << ",\"lastPublishedRssiDbm\":" << tx.lastReading().rssiDbm
        << ",\"lastPublishedStatusMask\":" << tx.lastReading().sensorStatusMask
        << ",\"lastPublishedResetReason\":" << static_cast<int>(tx.lastReading().resetReason)
        << "}"
        << ",\"sleep\":{"
        << "\"enteredDeepSleep\":" << e2e_json::fmtBool(snap.enteredDeepSleep)
        << ",\"durationUs\":" << snap.sleepDurationUs
        << ",\"holdReleasedBeforeU3On\":" << e2e_json::fmtBool(chk.holdReleasedBeforeU3On)
        << ",\"uartIsolatedBeforeU3Off\":" << e2e_json::fmtBool(chk.uartIsolatedBeforeU3Off)
        << ",\"holdEnabledBeforeSleep\":" << e2e_json::fmtBool(chk.holdEnabledBeforeSleep)
        << ",\"uartIsolatedBeforeWifiConnect\":" << e2e_json::fmtBool(chk.uartIsolatedBeforeWifiConnect)
        << ",\"networkDisconnectedBeforeSleep\":" << e2e_json::fmtBool(!snap.networkConnected)
        << ",\"gpio5HighAtSleep\":" << e2e_json::fmtBool(snap.gpio5.high)
        << ",\"gpio5HoldAtSleep\":" << e2e_json::fmtBool(snap.gpio5.hold)
        << ",\"globalHoldAtSleep\":" << e2e_json::fmtBool(snap.globalHold)
        << ",\"uartEndedAtSleep\":" << e2e_json::fmtBool(snap.uartEnded)
        << "}"
        << ",\"touchedPins\":[";
    bool first = true;
    for (uint8_t p : gpio.touchedPins()) {
        if (!first) oss << ",";
        oss << static_cast<int>(p);
        first = false;
    }
    oss << "],\"events\":" << e2e_json::emitEventsArray(log.events) << "}";
    return oss.str();
}

void setupCycleMocks(const std::map<std::string, std::string>& kv,
                     e2e_mocks::E2eUartPort& uart,
                     e2e_mocks::E2eI2cBus& i2c,
                     e2e_mocks::E2eNetworkClient& net,
                     e2e_mocks::E2eWebAppTransport& tx) {
    uart.setStream(parseHexBytes(getStr(kv, "frames_hex", "")), getU32(kv, "stall_ms", 0));
    i2c.setReg16(0x36, 0x02, static_cast<uint16_t>(getU32(kv, "vcell_hex", 0xCA00)));
    i2c.setReg16(0x36, 0x04, static_cast<uint16_t>(getU32(kv, "soc_hex", 0x5000)));
    i2c.setReg16(0x36, 0x08, static_cast<uint16_t>(getU32(kv, "version_hex", 0x0012)));
    if (getBool(kv, "nack_i2c", false)) {
        i2c.injectReadNackAll(true);
    }
    net.connectSuccess = getBool(kv, "wifi_ok", true);
    net.connectLatencyMs = getU32(kv, "wifi_latency_ms", 500);
    net.simulatedRssiDbm = getInt(kv, "rssi_dbm", -68);

    tx.connectOk = getBool(kv, "tx_connect_ok", true);
    tx.connectLatencyMs = getU32(kv, "tx_connect_latency_ms", 150);
    tx.publishOk = getBool(kv, "tx_publish_ok", true);
}

int cmdWakeCycle(const std::map<std::string, std::string>& kv) {
    auto cfg = buildNodeConfig(kv);
    const uint8_t rr = static_cast<uint8_t>(getInt(kv, "reset_reason", 1));
    e2e_mocks::EventLog log;
    e2e_mocks::E2eClock clock(log);
    e2e_mocks::E2eGpioController gpio(log, clock);
    e2e_mocks::E2eUartPort uart(log, clock);
    e2e_mocks::E2eI2cBus i2c(log, clock);
    e2e_mocks::E2eNetworkClient net(log, clock);
    e2e_mocks::E2ePowerSleepController sleepCtrl(log, clock, gpio, uart, net, rr);
    e2e_mocks::E2eWebAppTransport tx(log, clock);

    setupCycleMocks(kv, uart, i2c, net, tx);
    e2e_contract::NodeRunner runner(cfg, gpio, uart, i2c, clock, net, sleepCtrl, tx);
    auto rep = runner.runWakeCycle(rr);

    std::cout << emitWakeCycleResult(cfg, rep, log, clock, gpio, net, tx, sleepCtrl) << "\n";
    return 0;
}

int cmdSwapTransportCheck(const std::map<std::string, std::string>& kv) {
    auto cfg = buildNodeConfig(kv);
    const uint8_t rr = static_cast<uint8_t>(getInt(kv, "reset_reason", 1));

    e2e_mocks::EventLog logA;
    e2e_mocks::E2eClock clkA(logA);
    e2e_mocks::E2eGpioController gpioA(logA, clkA);
    e2e_mocks::E2eUartPort uartA(logA, clkA);
    e2e_mocks::E2eI2cBus i2cA(logA, clkA);
    e2e_mocks::E2eNetworkClient netA(logA, clkA);
    e2e_mocks::E2ePowerSleepController slpA(logA, clkA, gpioA, uartA, netA, rr);
    e2e_mocks::E2eWebAppTransport txA(logA, clkA);
    setupCycleMocks(kv, uartA, i2cA, netA, txA);
    e2e_contract::NodeRunner runnerA(cfg, gpioA, uartA, i2cA, clkA, netA, slpA, txA);
    auto repA = runnerA.runWakeCycle(rr);

    e2e_mocks::EventLog logB;
    e2e_mocks::E2eClock clkB(logB);
    e2e_mocks::E2eGpioController gpioB(logB, clkB);
    e2e_mocks::E2eUartPort uartB(logB, clkB);
    e2e_mocks::E2eI2cBus i2cB(logB, clkB);
    e2e_mocks::E2eNetworkClient netB(logB, clkB);
    e2e_mocks::E2ePowerSleepController slpB(logB, clkB, gpioB, uartB, netB, rr);
    e2e_mocks::AltWebAppTransport txB(logB, clkB);
    setupCycleMocks(kv, uartB, i2cB, netB, txB);
    e2e_contract::NodeRunner runnerB(cfg, gpioB, uartB, i2cB, clkB, netB, slpB, txB);
    auto repB = runnerB.runWakeCycle(rr);

    std::cout << "{\"primary\":" << emitWakeCycleResult(cfg, repA, logA, clkA, gpioA, netA, txA, slpA)
              << ",\"alternate\":" << emitWakeCycleResult(cfg, repB, logB, clkB, gpioB, netB, txB, slpB)
              << "}\n";
    return 0;
}

std::string emitProfileJson(const e2e_contract::NodeConfig& cfg) {
    std::ostringstream oss;
    oss << "{\"nodeId\":\"" << nodeIdStr(cfg.nodeId) << "\""
        << ",\"sensorPowerPin\":" << static_cast<int>(cfg.pins.sensorPowerEnPin)
        << ",\"sensorPowerActiveLow\":" << e2e_json::fmtBool(cfg.pins.sensorPowerActiveLow)
        << ",\"i2cSdaPin\":" << static_cast<int>(cfg.pins.i2cSdaPin)
        << ",\"i2cSclPin\":" << static_cast<int>(cfg.pins.i2cSclPin)
        << ",\"max17048Addr\":" << 0x36
        << ",\"uartRxPin\":" << static_cast<int>(cfg.pins.uartRxPin)
        << ",\"uartTxPin\":" << static_cast<int>(cfg.pins.uartTxPin)
        << ",\"baudRate\":" << cfg.uart.baudRate
        << ",\"tankShape\":\"" << (cfg.tank.shape == e2e_contract::TankShape::Rectangular ? "rect" : "cyl_vert") << "\""
        << ",\"mountMode\":\"" << (cfg.tank.mountMode == e2e_contract::SensorMountMode::TopDownDistance ? "top_down" : "submersible") << "\""
        << ",\"diameterCm\":" << e2e_json::fmtFloat(cfg.tank.diameterCm)
        << ",\"lengthCm\":" << e2e_json::fmtFloat(cfg.tank.lengthCm)
        << ",\"widthCm\":" << e2e_json::fmtFloat(cfg.tank.widthCm)
        << ",\"maxDepthCm\":" << e2e_json::fmtFloat(cfg.tank.maxDepthCm)
        << ",\"mountHeightCm\":" << e2e_json::fmtFloat(cfg.tank.mountHeightCm)
        << ",\"lowWaterPct\":" << e2e_json::fmtFloat(cfg.alerts.lowWaterPct)
        << ",\"tankFullPct\":" << e2e_json::fmtFloat(cfg.alerts.tankFullPct)
        << ",\"lowBattPct\":" << e2e_json::fmtFloat(cfg.alerts.lowBatteryPct)
        << ",\"wifiTimeoutMs\":" << cfg.wifiConnectTimeoutMs
        << ",\"normalSleepSec\":" << cfg.normalSleepSeconds
        << ",\"lowBattSleepSec\":" << cfg.lowBatterySleepSeconds
        << "}";
    return oss.str();
}

int cmdProfileCheck() {
    auto roof = node_profiles::makeRoofProfile();
    auto courtyard = node_profiles::makeCourtyardProfile();
    std::cout << "{\"roof\":" << emitProfileJson(roof)
              << ",\"courtyard\":" << emitProfileJson(courtyard)
              << "}\n";
    return 0;
}

} // namespace

int main(int argc, char** argv) {
    std::string mode;
    std::string kvRaw;
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--mode" && i + 1 < argc) {
            mode = argv[++i];
        } else if (arg == "--kv" && i + 1 < argc) {
            kvRaw = argv[++i];
        } else if (arg == "--config-file" && i + 1 < argc) {
            std::ifstream ifs(argv[++i]);
            if (!ifs) {
                std::cerr << "Failed to open config file\n";
                return 2;
            }
            std::ostringstream ss;
            ss << ifs.rdbuf();
            kvRaw = ss.str();
        }
    }

    auto kv = parseKvString(kvRaw);
    if (mode == "uart_parse") return cmdUartParse(kv);
    if (mode == "tank_calc") return cmdTankCalc(kv);
    if (mode == "max17048") return cmdMax17048(kv);
    if (mode == "alerts") return cmdAlerts(kv);
    if (mode == "power_seq") return cmdPowerSeq(kv);
    if (mode == "wake_cycle") return cmdWakeCycle(kv);
    if (mode == "profile_check") return cmdProfileCheck();
    if (mode == "swap_transport_check") return cmdSwapTransportCheck(kv);

    std::cerr << "Unknown or missing --mode: " << mode << "\n";
    return 2;
}
