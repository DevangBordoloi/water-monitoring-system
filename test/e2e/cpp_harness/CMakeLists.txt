cmake_minimum_required(VERSION 3.20)
project(water_e2e_harness LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT DEFINED WATER_SUT_ROOT)
    get_filename_component(WATER_SUT_ROOT "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
endif()
file(TO_CMAKE_PATH "${WATER_SUT_ROOT}" WATER_SUT_ROOT)

set(WATER_CORE_INC "${WATER_SUT_ROOT}/lib/water_core/include")
set(WATER_CORE_SRC_DIR "${WATER_SUT_ROOT}/lib/water_core/src")
set(WATER_TARGET_SRC_DIR "${WATER_SUT_ROOT}/src")

file(GLOB WATER_CORE_SOURCES CONFIGURE_DEPENDS "${WATER_CORE_SRC_DIR}/*.cpp")
if(NOT WATER_CORE_SOURCES)
    message(FATAL_ERROR "No water_core sources found in ${WATER_CORE_SRC_DIR}")
endif()

if(MSVC)
    add_compile_options(/W4 /EHsc)
else()
    add_compile_options(-Wall -Wextra -Wpedantic)
endif()

add_executable(water_e2e_harness
    "${CMAKE_CURRENT_LIST_DIR}/main.cpp"
    ${WATER_CORE_SOURCES}
)
target_include_directories(water_e2e_harness PRIVATE
    "${WATER_CORE_INC}"
    "${WATER_TARGET_SRC_DIR}"
    "${CMAKE_CURRENT_LIST_DIR}"
)

add_executable(custom_webapp_probe
    "${CMAKE_CURRENT_LIST_DIR}/custom_webapp_probe.cpp"
    ${WATER_CORE_SOURCES}
)
target_include_directories(custom_webapp_probe PRIVATE
    "${WATER_CORE_INC}"
    "${WATER_TARGET_SRC_DIR}"
    "${CMAKE_CURRENT_LIST_DIR}"
)

# Standalone header purity probe: MUST NOT include ${WATER_TARGET_SRC_DIR} or any Arduino/ESP32 headers.
add_library(purity_probe OBJECT "${CMAKE_CURRENT_LIST_DIR}/purity_probe.cpp")
target_include_directories(purity_probe PRIVATE "${WATER_CORE_INC}")
