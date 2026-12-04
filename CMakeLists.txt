cmake_minimum_required(VERSION 3.16)

project(water_monitoring_native
    VERSION 1.0.0
    DESCRIPTION "Host/native C++17 build and unit tests for water_core"
    LANGUAGES CXX
)

set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

option(WATER_ENABLE_WARNINGS_AS_ERRORS "Treat compiler warnings as errors" ON)

add_library(water_strict_flags INTERFACE)
target_compile_features(water_strict_flags INTERFACE cxx_std_17)

if(MSVC)
    target_compile_options(water_strict_flags INTERFACE
        /W4
        /permissive-
        /EHsc
        $<$<BOOL:${WATER_ENABLE_WARNINGS_AS_ERRORS}>:/WX>
    )
    target_compile_definitions(water_strict_flags INTERFACE
        _USE_MATH_DEFINES
    )
else()
    target_compile_options(water_strict_flags INTERFACE
        -Wall
        -Wextra
        -pedantic
        $<$<BOOL:${WATER_ENABLE_WARNINGS_AS_ERRORS}>:-Werror>
    )
endif()

# Pure C++17 domain library (zero Arduino / ESP32 / Wi-Fi / Blynk dependencies)
add_library(water_core STATIC
    lib/water_core/src/UartWaterSensor.cpp
    lib/water_core/src/TankCalibration.cpp
    lib/water_core/src/Max17048Driver.cpp
    lib/water_core/src/AlertEvaluator.cpp
    lib/water_core/src/PowerSequencer.cpp
    lib/water_core/src/NodeRunner.cpp
)

target_include_directories(water_core
    PUBLIC
        $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/lib/water_core/include>
)

target_compile_features(water_core PUBLIC cxx_std_17)
target_link_libraries(water_core PRIVATE water_strict_flags)

include(CTest)

if(BUILD_TESTING)
    add_executable(water_core_tests
        test/native/test_main.cpp
        test/native/test_uart_sensor.cpp
        test/native/test_tank_calibration.cpp
        test/native/test_max17048.cpp
        test/native/test_alerts_and_power.cpp
        test/native/test_node_runner_failsafe.cpp
    )

    target_include_directories(water_core_tests
        PRIVATE
            ${CMAKE_CURRENT_SOURCE_DIR}/test/native
    )

    target_link_libraries(water_core_tests
        PRIVATE
            water_core
            water_strict_flags
    )

    add_test(NAME WaterCore.UartSensor         COMMAND water_core_tests --suite UartSensor)
    add_test(NAME WaterCore.TankCalibration    COMMAND water_core_tests --suite TankCalibration)
    add_test(NAME WaterCore.Max17048           COMMAND water_core_tests --suite Max17048)
    add_test(NAME WaterCore.AlertsAndPower     COMMAND water_core_tests --suite AlertsAndPower)
    add_test(NAME WaterCore.NodeRunnerFailsafe COMMAND water_core_tests --suite NodeRunnerFailsafe)
endif()
