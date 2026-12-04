#include "TestHarness.h"
#include "water_core/TankCalibration.h"

#include <cmath>
#include <limits>

namespace {
constexpr double kPi = 3.14159265358979323846;
}  // namespace

TEST_CASE(TankCalibration, CylinderVertical_EmptyHalfFullOverfill) {
    water_core::TankGeometry geom{};
    geom.shape = water_core::TankShape::CylinderVertical;
    geom.mountMode = water_core::SensorMountMode::SubmersibleBottom;
    geom.diameterCm = 110.0f;
    geom.maxDepthCm = 120.0f;
    geom.mountHeightCm = 0.0f;

    const double fullLiters = (kPi * 55.0 * 55.0 * 120.0) / 1000.0;  // ~1140.398 L

    const auto empty = water_core::TankCalibration::calculate(geom, 0.0f);
    EXPECT_TRUE(empty.valid);
    EXPECT_NEAR(empty.depthCm, 0.0f, 1e-4f);
    EXPECT_NEAR(empty.fillPercent, 0.0f, 1e-4f);
    EXPECT_NEAR(empty.volumeLiters, 0.0f, 1e-4f);

    const auto half = water_core::TankCalibration::calculate(geom, 60.0f);
    EXPECT_TRUE(half.valid);
    EXPECT_NEAR(half.depthCm, 60.0f, 1e-4f);
    EXPECT_NEAR(half.fillPercent, 50.0f, 1e-4f);
    EXPECT_NEAR(half.volumeLiters, fullLiters * 0.5, 0.05);

    const auto full = water_core::TankCalibration::calculate(geom, 120.0f);
    EXPECT_TRUE(full.valid);
    EXPECT_NEAR(full.depthCm, 120.0f, 1e-4f);
    EXPECT_NEAR(full.fillPercent, 100.0f, 1e-4f);
    EXPECT_NEAR(full.volumeLiters, fullLiters, 0.05);

    const auto overfull = water_core::TankCalibration::calculate(geom, 145.0f);
    EXPECT_TRUE(overfull.valid);
    EXPECT_NEAR(overfull.depthCm, 120.0f, 1e-4f);
    EXPECT_NEAR(overfull.fillPercent, 100.0f, 1e-4f);
    EXPECT_NEAR(overfull.volumeLiters, fullLiters, 0.05);
}

TEST_CASE(TankCalibration, TopDownDistance_DeadZoneAndCalibrationOffsets) {
    water_core::TankGeometry geom{};
    geom.shape = water_core::TankShape::Rectangular;
    geom.mountMode = water_core::SensorMountMode::TopDownDistance;
    geom.widthCm = 100.0f;
    geom.lengthCm = 100.0f;
    geom.mountHeightCm = 200.0f;
    geom.maxDepthCm = 180.0f;
    geom.deadZoneCm = 15.0f;
    geom.zeroOffsetMm = 20.0f;  // +2.0 cm offset
    geom.scaleFactor = 1.0f;

    // Raw distance 210 cm -> adjusted 212 cm -> depth -12 cm -> clamped 0
    const auto belowFloor = water_core::TankCalibration::calculate(geom, 210.0f);
    EXPECT_TRUE(belowFloor.valid);
    EXPECT_FALSE(belowFloor.inDeadZone);
    EXPECT_NEAR(belowFloor.depthCm, 0.0f, 1e-4f);
    EXPECT_NEAR(belowFloor.fillPercent, 0.0f, 1e-4f);

    // Raw distance 108 cm -> adjusted 110 cm -> depth = 200 - 110 = 90 cm (50%)
    const auto mid = water_core::TankCalibration::calculate(geom, 108.0f);
    EXPECT_TRUE(mid.valid);
    EXPECT_FALSE(mid.inDeadZone);
    EXPECT_NEAR(mid.depthCm, 90.0f, 1e-4f);
    EXPECT_NEAR(mid.fillPercent, 50.0f, 1e-4f);
    EXPECT_NEAR(mid.volumeLiters, 900.0f, 0.01f);

    // Raw distance 8 cm -> adjusted 10 cm (< deadZone 15 cm) -> depth 190 -> clamped 180 cm (100%)
    const auto blindZone = water_core::TankCalibration::calculate(geom, 8.0f);
    EXPECT_TRUE(blindZone.valid);
    EXPECT_TRUE(blindZone.inDeadZone);
    EXPECT_NEAR(blindZone.depthCm, 180.0f, 1e-4f);
    EXPECT_NEAR(blindZone.fillPercent, 100.0f, 1e-4f);
    EXPECT_NEAR(blindZone.volumeLiters, 1800.0f, 0.01f);
}

TEST_CASE(TankCalibration, Rectangular_CourtyardSump) {
    water_core::TankGeometry geom{};
    geom.shape = water_core::TankShape::Rectangular;
    geom.mountMode = water_core::SensorMountMode::SubmersibleBottom;
    geom.lengthCm = 160.0f;
    geom.widthCm = 125.0f;
    geom.maxDepthCm = 100.0f;

    const auto r0 = water_core::TankCalibration::calculate(geom, 0.0f);
    const auto r25 = water_core::TankCalibration::calculate(geom, 25.0f);
    const auto r100 = water_core::TankCalibration::calculate(geom, 100.0f);
    const auto r115 = water_core::TankCalibration::calculate(geom, 115.0f);

    EXPECT_NEAR(r0.volumeLiters, 0.0f, 1e-4f);
    EXPECT_NEAR(r25.volumeLiters, 500.0f, 1e-3f);
    EXPECT_NEAR(r25.fillPercent, 25.0f, 1e-4f);
    EXPECT_NEAR(r100.volumeLiters, 2000.0f, 1e-3f);
    EXPECT_NEAR(r115.volumeLiters, 2000.0f, 1e-3f);
    EXPECT_NEAR(r115.fillPercent, 100.0f, 1e-4f);
}

TEST_CASE(TankCalibration, CylinderHorizontal_MathAndDomainGuards) {
    water_core::TankGeometry geom{};
    geom.shape = water_core::TankShape::CylinderHorizontal;
    geom.mountMode = water_core::SensorMountMode::SubmersibleBottom;
    geom.diameterCm = 100.0f;  // r = 50 cm
    geom.lengthCm = 200.0f;

    // maxDepthCm > diameterCm must be rejected for horizontal cylinders
    geom.maxDepthCm = 120.0f;
    EXPECT_FALSE(water_core::TankCalibration::isValidGeometry(geom));
    EXPECT_FALSE(water_core::TankCalibration::calculate(geom, 50.0f).valid);

    // Valid maxDepthCm == diameterCm
    geom.maxDepthCm = 100.0f;
    EXPECT_TRUE(water_core::TankCalibration::isValidGeometry(geom));

    const double fullLiters = (kPi * 50.0 * 50.0 * 200.0) / 1000.0;  // ~1570.7963 L

    const auto h0 = water_core::TankCalibration::calculate(geom, 0.0f);
    EXPECT_TRUE(h0.valid);
    EXPECT_NEAR(h0.volumeLiters, 0.0f, 1e-4f);

    // Tiny positive depth h = 1e-5 cm: must not return NaN or negative volume
    const auto hTiny = water_core::TankCalibration::calculate(geom, 1e-5f);
    EXPECT_TRUE(hTiny.valid);
    EXPECT_GE(hTiny.volumeLiters, 0.0f);

    // Quarter diameter (h = 25 cm): circular segment ~19.5501% of full area
    const auto h25 = water_core::TankCalibration::calculate(geom, 25.0f);
    EXPECT_TRUE(h25.valid);
    EXPECT_NEAR(h25.volumeLiters / fullLiters, 0.195501, 1e-4);

    // Halfway (h = 50 cm = r): exact half cylinder
    const auto h50 = water_core::TankCalibration::calculate(geom, 50.0f);
    EXPECT_TRUE(h50.valid);
    EXPECT_NEAR(h50.volumeLiters, fullLiters * 0.5, 0.05);

    // Full diameter (h = 100 cm = 2r)
    const auto h100 = water_core::TankCalibration::calculate(geom, 100.0f);
    EXPECT_TRUE(h100.valid);
    EXPECT_NEAR(h100.fillPercent, 100.0f, 1e-4f);
    EXPECT_NEAR(h100.volumeLiters, fullLiters, 0.05);

    // Over diameter (h = 110 cm > 2r): directly test calculateVolumeLiters h >= 2r guard
    const float vol110 = water_core::TankCalibration::calculateVolumeLiters(geom, 110.0f);
    EXPECT_NEAR(vol110, fullLiters, 0.05);

    const auto overfull = water_core::TankCalibration::calculate(geom, 110.0f);
    EXPECT_TRUE(overfull.valid);
    EXPECT_NEAR(overfull.depthCm, 100.0f, 1e-4f);
    EXPECT_NEAR(overfull.fillPercent, 100.0f, 1e-4f);
    EXPECT_NEAR(overfull.volumeLiters, fullLiters, 0.05);
}

TEST_CASE(TankCalibration, InvalidOrNonFiniteDimensions) {
    const float qnan = std::numeric_limits<float>::quiet_NaN();
    const float inf = std::numeric_limits<float>::infinity();

    water_core::TankGeometry badDiam{};
    badDiam.shape = water_core::TankShape::CylinderVertical;
    badDiam.diameterCm = 0.0f;
    EXPECT_FALSE(water_core::TankCalibration::isValidGeometry(badDiam));
    EXPECT_FALSE(water_core::TankCalibration::calculate(badDiam, 50.0f).valid);

    water_core::TankGeometry badMaxDepth{};
    badMaxDepth.maxDepthCm = -10.0f;
    EXPECT_FALSE(water_core::TankCalibration::calculate(badMaxDepth, 50.0f).valid);

    water_core::TankGeometry good{};
    EXPECT_FALSE(water_core::TankCalibration::calculate(good, qnan).valid);
    EXPECT_FALSE(water_core::TankCalibration::calculate(good, inf).valid);
    EXPECT_NEAR(water_core::TankCalibration::calculateVolumeLiters(good, qnan), 0.0f, 1e-6f);
}

TEST_CASE(TankCalibration, CylinderHorizontal_SmallRatioTaylorAndMonotonicity) {
    // Extreme small h/r down to r/h = 5e9 (diam = 100000 cm, h = 1e-5 cm)
    {
        water_core::TankGeometry geom{};
        geom.shape = water_core::TankShape::CylinderHorizontal;
        geom.mountMode = water_core::SensorMountMode::SubmersibleBottom;
        geom.diameterCm = 100000.0f;  // r = 50000 cm
        geom.lengthCm = 1000.0f;
        geom.maxDepthCm = 100000.0f;

        const auto r1e5 = water_core::TankCalibration::calculate(geom, 1e-5f);
        const auto r1e4 = water_core::TankCalibration::calculate(geom, 1e-4f);
        const auto r1e3 = water_core::TankCalibration::calculate(geom, 1e-3f);

        EXPECT_TRUE(r1e5.valid);
        EXPECT_TRUE(r1e4.valid);
        EXPECT_TRUE(r1e3.valid);

        // Analytical leading Taylor reference: (4/3)*sqrt(2*r)*h^(3/2)*length/1000
        const double ref1e5 = (4.0 / 3.0) * std::sqrt(100000.0) * 1e-5 * std::sqrt(1e-5);
        const double ref1e4 = (4.0 / 3.0) * std::sqrt(100000.0) * 1e-4 * std::sqrt(1e-4);

        EXPECT_NEAR(r1e5.volumeLiters, ref1e5, ref1e5 * 1e-4);
        EXPECT_NEAR(r1e4.volumeLiters, ref1e4, ref1e4 * 1e-4);

        // Strictly monotonic across tiny depths
        EXPECT_GT(r1e5.volumeLiters, 0.0f);
        EXPECT_LT(r1e5.volumeLiters, r1e4.volumeLiters);
        EXPECT_LT(r1e4.volumeLiters, r1e3.volumeLiters);
    }

    // Smooth continuity across the h/r = 1e-3 switch boundary (r = 100 cm -> h = 0.1 cm)
    {
        water_core::TankGeometry geom{};
        geom.shape = water_core::TankShape::CylinderHorizontal;
        geom.mountMode = water_core::SensorMountMode::SubmersibleBottom;
        geom.diameterCm = 200.0f;  // r = 100 cm
        geom.lengthCm = 100.0f;
        geom.maxDepthCm = 200.0f;

        const float belowSwitch = water_core::TankCalibration::calculateVolumeLiters(geom, 0.0999f);
        const float aboveSwitch = water_core::TankCalibration::calculateVolumeLiters(geom, 0.1001f);

        EXPECT_GT(belowSwitch, 0.0f);
        EXPECT_LT(belowSwitch, aboveSwitch);
        // At h/r = 1e-3, (4/3)*sqrt(200)*(0.1)^1.5*(1 - 0.00015)*100/1000 ~= 0.059619 L
        EXPECT_NEAR(belowSwitch, 0.05953f, 1e-4f);
        EXPECT_NEAR(aboveSwitch, 0.05971f, 1e-4f);
    }
}

TEST_CASE(TankCalibration, VolumeFloatOverflowRejectedGracefully) {
    // Rectangular overflow (1e15^3 / 1000 = 1e42 > FLT_MAX)
    {
        water_core::TankGeometry geom{};
        geom.shape = water_core::TankShape::Rectangular;
        geom.widthCm = 1e15f;
        geom.lengthCm = 1e15f;
        geom.maxDepthCm = 1e15f;

        const auto res = water_core::TankCalibration::calculate(geom, 1e15f);
        EXPECT_FALSE(res.valid);
        EXPECT_EQ(res.depthCm, 0.0f);
        EXPECT_EQ(res.fillPercent, 0.0f);
        EXPECT_EQ(res.volumeLiters, 0.0f);
        EXPECT_FALSE(res.inDeadZone);

        const float vol = water_core::TankCalibration::calculateVolumeLiters(geom, 1e15f);
        EXPECT_TRUE(std::isfinite(vol));
        EXPECT_EQ(vol, 0.0f);
    }

    // CylinderVertical overflow
    {
        water_core::TankGeometry geom{};
        geom.shape = water_core::TankShape::CylinderVertical;
        geom.diameterCm = 1e15f;
        geom.maxDepthCm = 1e15f;

        const auto res = water_core::TankCalibration::calculate(geom, 1e15f);
        EXPECT_FALSE(res.valid);
        EXPECT_EQ(res.volumeLiters, 0.0f);

        const float vol = water_core::TankCalibration::calculateVolumeLiters(geom, 1e15f);
        EXPECT_TRUE(std::isfinite(vol));
        EXPECT_EQ(vol, 0.0f);
    }

    // CylinderHorizontal overflow
    {
        water_core::TankGeometry geom{};
        geom.shape = water_core::TankShape::CylinderHorizontal;
        geom.diameterCm = 1e15f;
        geom.lengthCm = 1e15f;
        geom.maxDepthCm = 1e15f;

        const auto res = water_core::TankCalibration::calculate(geom, 1e15f);
        EXPECT_FALSE(res.valid);
        EXPECT_EQ(res.volumeLiters, 0.0f);

        const float vol = water_core::TankCalibration::calculateVolumeLiters(geom, 1e15f);
        EXPECT_TRUE(std::isfinite(vol));
        EXPECT_EQ(vol, 0.0f);
    }
}
