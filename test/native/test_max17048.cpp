#include "MockHal.h"
#include "TestHarness.h"
#include "water_core/Max17048Driver.h"

TEST_CASE(Max17048, VcellAndSocConversion) {
    water_core_test::MockHalBundle hal;
    water_core::Max17048Driver driver(hal.i2c);

    hal.i2c.setReg16BE(0x36U, 0x08U, 0x0012U);  // VERSION
    hal.i2c.setReg16BE(0x36U, 0x02U, 0xB400U);  // 46080 * 78.125uV = 3.600V
    hal.i2c.setReg16BE(0x36U, 0x04U, 0x3280U);  // 50 + 128/256 = 50.5%

    auto r1 = driver.read();
    EXPECT_TRUE(r1.valid);
    EXPECT_EQ(r1.status, water_core::Max17048Status::Ok);
    EXPECT_EQ(r1.version, 0x0012U);
    EXPECT_NEAR(r1.volts, 3.600f, 1e-4f);
    EXPECT_NEAR(r1.socPercent, 50.5f, 1e-4f);

    // 4.250V = 54400 = 0xD480, SOC > 100% = 0x6900 (105.0%) -> clamped to 100.0%
    hal.i2c.setReg16BE(0x36U, 0x02U, 0xD480U);
    hal.i2c.setReg16BE(0x36U, 0x04U, 0x6900U);
    auto r2 = driver.read();
    EXPECT_TRUE(r2.valid);
    EXPECT_NEAR(r2.volts, 4.250f, 1e-4f);
    EXPECT_NEAR(r2.rawSocPercent, 105.0f, 1e-4f);
    EXPECT_NEAR(r2.socPercent, 100.0f, 1e-4f);
}

TEST_CASE(Max17048, BigEndianByteOrderCheck) {
    water_core_test::MockHalBundle hal;
    water_core::Max17048Driver driver(hal.i2c);

    // Load MSB first [0x64, 0x80] -> must decode as 0x6480 (100.5%), NOT 0x8064 (128.39%)
    hal.i2c.setRegBytes(0x36U, 0x08U, {0x00U, 0x11U});
    hal.i2c.setRegBytes(0x36U, 0x02U, {0xC8U, 0x00U});  // 51200 * 78.125uV = 4.000V
    hal.i2c.setRegBytes(0x36U, 0x04U, {0x64U, 0x80U});

    const auto r = driver.read();
    EXPECT_TRUE(r.valid);
    EXPECT_EQ(r.rawSoc, 0x6480U);
    EXPECT_NEAR(r.rawSocPercent, 100.5f, 1e-4f);
    EXPECT_NEAR(r.socPercent, 100.0f, 1e-4f);
}

TEST_CASE(Max17048, VersionProbe_RejectsZeroAndFFFF) {
    water_core_test::MockHalBundle hal;
    water_core::Max17048Driver driver(hal.i2c);
    std::uint16_t ver = 0U;

    hal.i2c.setReg16BE(0x36U, 0x08U, 0x0012U);
    EXPECT_EQ(driver.probe(ver), water_core::Max17048Status::Ok);
    EXPECT_EQ(ver, 0x0012U);

    hal.i2c.setReg16BE(0x36U, 0x08U, 0x0000U);
    EXPECT_EQ(driver.probe(ver), water_core::Max17048Status::InvalidDeviceVersion);
    EXPECT_FALSE(driver.read().valid);

    hal.i2c.setReg16BE(0x36U, 0x08U, 0xFFFFU);
    EXPECT_EQ(driver.probe(ver), water_core::Max17048Status::InvalidDeviceVersion);
    EXPECT_FALSE(driver.read().valid);
}

TEST_CASE(Max17048, VoltageFaults_ZeroAndOver5V) {
    water_core_test::MockHalBundle hal;
    water_core::Max17048Driver driver(hal.i2c);

    hal.i2c.setReg16BE(0x36U, 0x08U, 0x0012U);
    hal.i2c.setReg16BE(0x36U, 0x04U, 0x3200U);

    hal.i2c.setReg16BE(0x36U, 0x02U, 0x0000U);  // 0.0V fault
    auto rZero = driver.read();
    EXPECT_FALSE(rZero.valid);
    EXPECT_EQ(rZero.status, water_core::Max17048Status::VoltageOutOfRange);

    hal.i2c.setReg16BE(0x36U, 0x02U, 0xFFFFU);  // 5.1199V > 5.0V fault
    auto rOver = driver.read();
    EXPECT_FALSE(rOver.valid);
    EXPECT_EQ(rOver.status, water_core::Max17048Status::VoltageOutOfRange);
}

TEST_CASE(Max17048, ConfigAthdAlertClearQuickStartAndSleep) {
    water_core_test::MockHalBundle hal;
    water_core::Max17048Driver driver(hal.i2c);

    // CONFIG initially 0x973C (RCOMP=0x97, ALRT=bit5=1, ATHD=0x1C=28 -> 4%)
    hal.i2c.setReg16BE(0x36U, 0x0CU, 0x973CU);
    hal.i2c.setReg16BE(0x36U, 0x06U, 0x0000U);

    EXPECT_EQ(driver.setAlertThresholdPct(20U), water_core::Max17048Status::Ok);
    // ATHD = 32 - 20 = 12 (0x0C), ALRT still 1 -> 0x972C
    std::uint16_t cfg = 0U;
    EXPECT_EQ(driver.readReg16(0x0CU, cfg), water_core::Max17048Status::Ok);
    EXPECT_EQ(cfg, 0x972CU);

    EXPECT_EQ(driver.clearAlertFlag(), water_core::Max17048Status::Ok);
    EXPECT_EQ(driver.readReg16(0x0CU, cfg), water_core::Max17048Status::Ok);
    EXPECT_EQ(cfg, 0x970CU);

    // QuickStart sets bit 14 (0x4000)
    EXPECT_EQ(driver.quickStart(), water_core::Max17048Status::Ok);
    std::uint16_t mode = 0U;
    EXPECT_EQ(driver.readReg16(0x06U, mode), water_core::Max17048Status::Ok);
    EXPECT_NE((mode & 0x4000U), 0U);

    // Enable & disable sleep
    EXPECT_EQ(driver.setSleepEnabled(true), water_core::Max17048Status::Ok);
    EXPECT_EQ(driver.readReg16(0x06U, mode), water_core::Max17048Status::Ok);
    EXPECT_EQ(driver.readReg16(0x0CU, cfg), water_core::Max17048Status::Ok);
    EXPECT_NE((mode & 0x2000U), 0U);
    EXPECT_NE((cfg & 0x0080U), 0U);

    EXPECT_EQ(driver.setSleepEnabled(false), water_core::Max17048Status::Ok);
    EXPECT_EQ(driver.readReg16(0x0CU, cfg), water_core::Max17048Status::Ok);
    EXPECT_EQ((cfg & 0x0080U), 0U);
}

TEST_CASE(Max17048, I2cNackAndBusFault) {
    water_core_test::MockHalBundle hal;
    water_core::Max17048Driver driver(hal.i2c);

    hal.i2c.setReg16BE(0x36U, 0x08U, 0x0012U);
    hal.i2c.setReg16BE(0x36U, 0x02U, 0xB400U);
    hal.i2c.setReg16BE(0x36U, 0x04U, 0x3200U);

    hal.i2c.failAll = true;
    const auto rFailAll = driver.read();
    EXPECT_FALSE(rFailAll.valid);
    EXPECT_EQ(rFailAll.status, water_core::Max17048Status::I2cBusError);

    hal.i2c.failAll = false;
    hal.i2c.failReadRegs.insert(0x04U);  // NACK on SOC read
    const auto rSocNack = driver.read();
    EXPECT_FALSE(rSocNack.valid);
    EXPECT_EQ(rSocNack.status, water_core::Max17048Status::I2cBusError);
}
