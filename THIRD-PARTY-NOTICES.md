# Third party notices

LSE Terminal bundles the following open source components, each used under its
own license. License texts are in the linked projects.

## Bundled directly (lse_terminal/ui/static/vendor/)

- TradingView Lightweight Charts 4.2.0 - Apache License 2.0
  Copyright (c) 2024 TradingView, Inc.
  https://github.com/tradingview/lightweight-charts
- xterm.js and the fit addon - MIT License
  Copyright the xterm.js authors
  https://github.com/xtermjs/xterm.js

## Compiled into the chart bundle (lse_terminal/ui/static/chart/)

Direct dependencies; each pulls its own MIT/BSD-style tree.

- @radix-ui/react-checkbox 1.3.7 - MIT
- @radix-ui/react-dialog 1.1.19 - MIT
- @radix-ui/react-dropdown-menu 2.1.20 - MIT
- @radix-ui/react-label 2.1.11 - MIT
- @radix-ui/react-popover 1.1.19 - MIT
- @radix-ui/react-scroll-area 1.2.14 - MIT
- @radix-ui/react-select 2.3.3 - MIT
- @radix-ui/react-separator 1.1.11 - MIT
- @radix-ui/react-slot 1.3.0 - MIT
- @radix-ui/react-switch 1.3.3 - MIT
- @radix-ui/react-tabs 1.1.17 - MIT
- @radix-ui/react-toast 1.2.19 - MIT
- @radix-ui/react-toggle 1.1.14 - MIT
- @radix-ui/react-toggle-group 1.1.15 - MIT
- @radix-ui/react-tooltip 1.2.12 - MIT
- @react-three/drei 9.122.0 - MIT
- @react-three/fiber 8.18.0 - MIT
- @tanstack/react-query 5.101.2 - MIT
- @types/katex 0.16.8 - MIT
- class-variance-authority 0.7.1 - Apache-2.0
- clsx 2.1.1 - MIT
- date-fns 3.6.0 - MIT
- echarts 5.6.0 - Apache-2.0
- echarts-for-react 3.0.6 - MIT
- katex 0.18.1 - MIT
- lucide-react 0.400.0 - ISC
- react 18.3.1 - MIT
- react-day-picker 8.10.2 - MIT
- react-dom 18.3.1 - MIT
- react-router-dom 6.30.4 - MIT
- sonner 1.7.4 - MIT
- tailwind-merge 2.6.1 - MIT
- three 0.160.1 - MIT

## Pine Script worker

The chart uses PineTS 0.13.1 by LuxAlgo. The worker and the bundled PineTS browser build use AGPL-3.0-only. See the [license](lse_terminal/ui/static/pine/LICENSE) and [source details](lse_terminal/ui/static/pine/README.md).

## Desktop app

- Electron - MIT License (bundles Chromium and Node.js under their own licenses;
  the installer carries the generated Chromium license file)
- electron-updater - MIT License

## Model provider icons

Selected LobeHub Icons are bundled under the MIT License. Provider names and marks belong to their owners. [Source revision](https://github.com/lobehub/lobe-icons/tree/05260484d9f4de68f90cc87a634ae68fa4043efd) and [included license](lse_terminal/ui/static/assets/providers/LICENSE.txt).
