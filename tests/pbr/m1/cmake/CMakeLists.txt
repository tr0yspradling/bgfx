cmake_minimum_required(VERSION 3.21)
project(m1_inactive_cmake LANGUAGES C CXX)

if(NOT APPLE OR NOT CMAKE_SYSTEM_PROCESSOR STREQUAL "arm64")
    message(FATAL_ERROR "M1 CMake probe requires native Apple Silicon")
endif()

foreach(repo IN ITEMS bgfx bx bimg)
    string(TOUPPER "${repo}" key)
    file(REAL_PATH "${EXPECTED_${key}_DIR}" expected)
    file(REAL_PATH "${${key}_DIR}" selected)
    if(NOT selected STREQUAL expected)
        message(FATAL_ERROR "M1 rejected ${key}_DIR")
    endif()
endforeach()

set(FETCHCONTENT_FULLY_DISCONNECTED ON CACHE BOOL "" FORCE)
set(FETCHCONTENT_UPDATES_DISCONNECTED ON CACHE BOOL "" FORCE)

if(PROBE_MODE STREQUAL "source")
    foreach(feature IN ITEMS BGFX_BUILD_TOOLS BGFX_BUILD_EXAMPLES BGFX_CUSTOM_TARGETS BGFX_INSTALL)
        set(${feature} OFF CACHE BOOL "" FORCE)
    endforeach()
    add_compile_options(
        "$<$<COMPILE_LANGUAGE:CXX>:-fno-exceptions>"
        "$<$<COMPILE_LANGUAGE:CXX>:-fno-rtti>"
    )
    add_subdirectory("${WRAPPER_DIR}" wrapper EXCLUDE_FROM_ALL)
    add_executable(m1-source-probe source_probe.cpp)
    target_compile_features(m1-source-probe PRIVATE cxx_std_20)
    target_link_libraries(m1-source-probe PRIVATE bgfx bx)
    target_link_options(m1-source-probe PRIVATE
        "-Wl,-map,${CMAKE_CURRENT_BINARY_DIR}/source-probe.map"
    )
elseif(PROBE_MODE STREQUAL "archive")
    foreach(name IN ITEMS BGFX BIMG BX)
        if(NOT EXISTS "${${name}_ARCHIVE}")
            message(FATAL_ERROR "Missing ${name}_ARCHIVE")
        endif()
    endforeach()
    add_executable(m1-query query.cpp)
    target_compile_features(m1-query PRIVATE cxx_std_20)
    target_compile_options(m1-query PRIVATE -fno-exceptions -fno-rtti)
    target_include_directories(m1-query PRIVATE "${BGFX_DIR}/include" "${BX_DIR}/include")
    target_link_libraries(m1-query PRIVATE
        "${BGFX_ARCHIVE}" "${BIMG_ARCHIVE}" "${BX_ARCHIVE}"
        "-framework Cocoa" "-framework IOKit" "-framework OpenGL"
        "-framework QuartzCore" "-framework Metal"
        "-framework VideoToolbox" "-framework CoreMedia" "-framework CoreVideo"
    )
    target_link_options(m1-query PRIVATE
        "-Wl,-map,${CMAKE_CURRENT_BINARY_DIR}/query.map"
    )
else()
    message(FATAL_ERROR "Set PROBE_MODE to source or archive")
endif()
