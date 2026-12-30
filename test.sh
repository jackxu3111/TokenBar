#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
ditto Icons build/Icons
cp builtin_prices.json build/
/usr/bin/python3 -B -m unittest discover -s Tests
cp Assets/TokenBar.png build/TokenBar.png
sdk="${SDKROOT:-$(xcrun --sdk macosx --show-sdk-path)}"
if [[ -z "${SDKROOT:-}" && -d /Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk ]]; then sdk=/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk; fi
swiftc -sdk "$sdk" -target "$(uname -m)-apple-macos15.0"  -swift-version 6 -parse-as-library Sources/{AnnualSummary,AnnualSummaryView,AnnualSummaryWindow,MenuController,GlassStyle,SlidePanel,HoverRegion,Usage,CacheMetrics,CacheBreakdown,UsageDigest,ReportPreview,Exchange,Store,Dashboard,AgentPicker,AgentSettings,ProjectManager,RemoteSettings,ZonePicker,AgentIcon,Heatmap,Panel,Ranking,Pricing,LoginItemToggle}.swift Tests/Check.swift -o build/check
/usr/bin/python3 -IB collect.py Asia/Shanghai | build/check build/dashboard.png
