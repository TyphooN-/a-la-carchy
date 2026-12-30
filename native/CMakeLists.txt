cmake_minimum_required(VERSION 3.21)
project(a-la-carchy-review LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

find_package(Qt6 REQUIRED COMPONENTS Core Gui Network Qml Quick QuickControls2 Test)

# Everything but main.cpp, shared by the app and the tests, so each source
# compiles once and a new file in src/ needs no line here.
file(GLOB a-la-carchy-review_sources CONFIGURE_DEPENDS src/*.cpp src/*.h)
list(REMOVE_ITEM a-la-carchy-review_sources ${CMAKE_CURRENT_SOURCE_DIR}/src/main.cpp)
add_library(a-la-carchy-review_core STATIC ${a-la-carchy-review_sources})
target_include_directories(a-la-carchy-review_core PUBLIC src)
target_link_libraries(a-la-carchy-review_core PUBLIC
  Qt6::Core Qt6::Gui Qt6::Network Qt6::Qml Qt6::Quick Qt6::QuickControls2)
target_compile_options(a-la-carchy-review_core PUBLIC -Wall -Wextra)

# Keep the helper beside the GUI in both the build tree and the install.
# Cargo owns incremental Rust dependency tracking. No system CLI fallback.
find_program(CARGO cargo REQUIRED)
add_custom_target(review_cli
  COMMAND "${CARGO}" build --locked --release --manifest-path "${CMAKE_CURRENT_SOURCE_DIR}/../Cargo.toml"
          --target-dir "${CMAKE_CURRENT_BINARY_DIR}/rust"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different
          "${CMAKE_CURRENT_BINARY_DIR}/rust/release/a-la-carchy" "${CMAKE_CURRENT_BINARY_DIR}/a-la-carchy"
  BYPRODUCTS "${CMAKE_CURRENT_BINARY_DIR}/a-la-carchy"
  VERBATIM)

add_executable(a-la-carchy-review src/main.cpp src/resources.qrc)
add_dependencies(a-la-carchy-review review_cli)
target_link_libraries(a-la-carchy-review PRIVATE a-la-carchy-review_core)

# The tests load the real Main.qml, so they carry the resources too.
enable_testing()
add_executable(a-la-carchy-review_tests tests/a-la-carchy-review_tests.cpp src/resources.qrc)
add_dependencies(a-la-carchy-review_tests a-la-carchy-review)
target_link_libraries(a-la-carchy-review_tests PRIVATE a-la-carchy-review_core Qt6::Test)
add_test(NAME a-la-carchy-review_tests COMMAND a-la-carchy-review_tests)
set_tests_properties(a-la-carchy-review_tests PROPERTIES TIMEOUT 45 ENVIRONMENT "QT_QPA_PLATFORM=offscreen;QT_QUICK_BACKEND=software")

# `cmake --install build --prefix ~/.local` puts the app in the launcher
# before it is packaged; a package installs the same files under /usr.
include(GNUInstallDirs)
install(PROGRAMS "${CMAKE_CURRENT_BINARY_DIR}/a-la-carchy" DESTINATION ${CMAKE_INSTALL_BINDIR})
install(TARGETS a-la-carchy-review RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
install(FILES share/a-la-carchy-review.desktop DESTINATION ${CMAKE_INSTALL_DATADIR}/applications)
install(FILES share/a-la-carchy-review.svg DESTINATION ${CMAKE_INSTALL_DATADIR}/icons/hicolor/scalable/apps)
install(FILES LICENSE DESTINATION ${CMAKE_INSTALL_DATADIR}/licenses/a-la-carchy-review)
