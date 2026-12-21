import { createTheme } from "flowbite-react";
import type { CustomFlowbiteTheme } from "flowbite-react/types";

/**
 * Centralized Flowbite React theme overrides for Light mode and true AMOLED
 * black (#000000) / near-black elevated surfaces in dark mode, replacing
 * default slate/gray-800 backgrounds and scattered ad-hoc component overrides.
 */
export const amoledTheme = createTheme<CustomFlowbiteTheme>({
  card: {
    root: {
      base: "flex rounded-lg border border-gray-200 bg-white shadow-md dark:border-neutral-800 dark:bg-neutral-950",
    },
  },
  table: {
    root: {
      base: "w-full text-left text-sm text-gray-500 dark:text-neutral-300",
      shadow:
        "absolute left-0 top-0 -z-10 h-full w-full rounded-lg bg-white drop-shadow-md dark:bg-black",
    },
    head: {
      base: "group/head text-xs uppercase text-gray-700 dark:text-neutral-300",
      cell: {
        base: "bg-gray-50 px-3 py-2.5 group-first/head:first:rounded-tl-lg group-first/head:last:rounded-tr-lg dark:bg-neutral-950 dark:border-b dark:border-neutral-800",
      },
    },
    body: {
      cell: {
        base: "px-3 py-2 group-first/body:group-first/row:first:rounded-tl-lg group-first/body:group-first/row:last:rounded-tr-lg group-last/body:group-last/row:first:rounded-bl-lg group-last/body:group-last/row:last:rounded-br-lg",
      },
    },
    row: {
      base: "group/row",
      hovered: "hover:bg-gray-50 dark:hover:bg-neutral-950",
      striped: "odd:bg-white even:bg-gray-50 odd:dark:bg-black even:dark:bg-neutral-950",
    },
  },
  modal: {
    root: {
      show: {
        on: "flex bg-gray-900/50 dark:bg-black/80",
      },
    },
    content: {
      inner:
        "relative flex max-h-[90dvh] flex-col rounded-lg bg-white shadow-sm dark:border dark:border-neutral-800 dark:bg-neutral-950",
    },
    header: {
      base: "flex items-start justify-between rounded-t border-b border-gray-200 p-5 dark:border-neutral-800",
      title: "text-xl font-medium text-gray-900 dark:text-neutral-100",
      close: {
        base: "ml-auto inline-flex items-center rounded-lg bg-transparent p-1.5 text-sm text-gray-600 hover:bg-gray-200 hover:text-gray-900 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-white",
      },
    },
    footer: {
      base: "flex items-center space-x-2 rounded-b border-gray-200 p-6 dark:border-neutral-800",
    },
  },
  textInput: {
    field: {
      input: {
        colors: {
          gray: "border-gray-300 bg-gray-50 text-gray-900 focus:border-cyan-500 focus:ring-cyan-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-100 dark:placeholder-neutral-500 dark:focus:border-blue-500 dark:focus:ring-blue-500",
          warning:
            "border-amber-400 bg-amber-50 text-amber-900 placeholder-amber-700 focus:border-amber-500 focus:ring-amber-500 dark:border-amber-600 dark:bg-amber-950/60 dark:text-amber-200 dark:placeholder-amber-400 dark:focus:border-amber-500 dark:focus:ring-amber-500",
        },
      },
    },
  },
  textarea: {
    colors: {
      gray: "border-gray-300 bg-gray-50 text-gray-900 focus:border-cyan-500 focus:ring-cyan-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-100 dark:placeholder-neutral-500 dark:focus:border-blue-500 dark:focus:ring-blue-500",
    },
  },
  select: {
    field: {
      select: {
        colors: {
          gray: "border-gray-300 bg-gray-50 text-gray-900 focus:border-cyan-500 focus:ring-cyan-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-100 dark:placeholder-neutral-500 dark:focus:border-blue-500 dark:focus:ring-blue-500",
        },
      },
    },
  },
  fileInput: {
    colors: {
      gray: "border-gray-300 bg-gray-50 text-gray-900 focus:border-cyan-500 focus:ring-cyan-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-300 dark:placeholder-neutral-500 dark:focus:border-blue-500 dark:focus:ring-blue-500",
    },
  },
  checkbox: {
    base: "h-4 w-4 appearance-none rounded border border-gray-300 bg-gray-100 bg-[length:0.55em_0.55em] bg-center bg-no-repeat checked:border-transparent checked:bg-current checked:bg-check-icon focus:outline-hidden focus:ring-2 focus:ring-offset-2 dark:border-neutral-700 dark:bg-neutral-900",
    color: {
      default:
        "text-blue-600 focus:ring-blue-500 dark:ring-offset-neutral-950 dark:focus:ring-blue-600",
    },
  },
  radio: {
    base: "h-4 w-4 appearance-none rounded-full border border-gray-300 bg-gray-100 bg-[length:1em_1em] bg-center bg-no-repeat checked:border-transparent checked:bg-current checked:bg-dot-icon text-blue-600 focus:outline-hidden focus:ring-2 focus:ring-blue-500 focus:ring-offset-2 dark:border-neutral-700 dark:bg-neutral-900 dark:focus:bg-blue-600 dark:focus:ring-blue-600",
  },
  toggleSwitch: {
    root: {
      label: "ml-3 mt-0.5 text-start text-sm font-medium text-gray-900 dark:text-neutral-200",
    },
    toggle: {
      base: "relative rounded-full border border-gray-200 after:absolute after:rounded-full after:bg-white after:transition-all group-focus:ring-4 group-focus:ring-cyan-500/25",
      checked: {
        off: "border-gray-200 bg-gray-200 dark:border-neutral-700 dark:bg-neutral-800",
      },
    },
  },
  toast: {
    root: {
      base: "flex w-full max-w-xs items-center rounded-lg border border-gray-200 bg-white p-3 text-gray-700 shadow-sm dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200",
    },
    toggle: {
      base: "-m-1.5 ml-auto inline-flex h-8 w-8 rounded-lg bg-white p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-900 focus:ring-2 focus:ring-gray-300 dark:bg-neutral-900 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-white",
    },
  },
  popover: {
    base: "z-50 inline-block w-72 max-w-[100vw] rounded-lg border border-gray-200 bg-white text-left text-sm font-normal normal-case text-gray-700 shadow-xl outline-hidden dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-200",
    content: "z-10 overflow-hidden rounded-[7px] p-3",
    arrow: {
      base: "h-2 w-2 z-0 rotate-45 mix-blend-lighten bg-white border border-gray-200 dark:border-neutral-800 dark:bg-neutral-950 dark:mix-blend-color",
      placement: "-4px",
    },
  },
  tooltip: {
    target: "w-fit",
    base: "absolute z-50 inline-block rounded-lg px-3 py-2 text-xs font-medium shadow-xs",
    style: {
      dark: "bg-gray-900 text-white dark:border dark:border-neutral-700 dark:bg-neutral-900",
      light: "border border-gray-200 bg-white text-gray-900",
      auto: "border border-gray-200 bg-white text-gray-900 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100",
    },
    arrow: {
      base: "absolute z-10 h-2 w-2 rotate-45",
      style: {
        dark: "bg-gray-900 dark:bg-neutral-900",
        light: "bg-white",
        auto: "bg-white dark:bg-neutral-900",
      },
      placement: "-4px",
    },
  },
  alert: {
    base: "flex flex-col gap-2 rounded-lg p-4 text-sm",
    closeButton: {
      color: {
        info: "bg-cyan-100 text-cyan-600 hover:bg-cyan-200 focus:ring-cyan-400 dark:bg-cyan-950/60 dark:text-cyan-300 dark:hover:bg-cyan-900/80 dark:focus:ring-cyan-800",
        failure:
          "bg-red-100 text-red-600 hover:bg-red-200 focus:ring-red-400 dark:bg-red-950/60 dark:text-red-300 dark:hover:bg-red-900/80 dark:focus:ring-red-800",
        warning:
          "bg-amber-100 text-amber-600 hover:bg-amber-200 focus:ring-amber-400 dark:bg-amber-950/60 dark:text-amber-300 dark:hover:bg-amber-900/80 dark:focus:ring-amber-800",
        success:
          "bg-emerald-100 text-emerald-600 hover:bg-emerald-200 focus:ring-emerald-400 dark:bg-emerald-950/60 dark:text-emerald-300 dark:hover:bg-emerald-900/80 dark:focus:ring-emerald-800",
      },
    },
    color: {
      info: "border border-cyan-200 bg-cyan-50 text-cyan-800 dark:border-cyan-900/70 dark:bg-cyan-950/40 dark:text-cyan-200",
      failure:
        "border border-red-200 bg-red-50 text-red-800 dark:border-red-900/70 dark:bg-red-950/40 dark:text-red-200",
      warning:
        "border border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900/70 dark:bg-amber-950/40 dark:text-amber-200",
      success:
        "border border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/70 dark:bg-emerald-950/40 dark:text-emerald-200",
    },
  },
  progress: {
    base: "w-full overflow-hidden rounded-full bg-gray-200 dark:bg-neutral-800",
  },
  button: {
    // flowbite-react 0.12 moved padding to the root with fixed heights (h-8..h-[52px]);
    // use h-auto and restore the compact content-sized padding from the 0.10 inner span.
    size: {
      xs: "h-auto px-2 py-1 text-xs",
      sm: "h-auto px-3 py-1.5 text-sm",
      md: "h-auto px-4 py-2 text-sm",
      lg: "h-auto px-5 py-2.5 text-base",
      xl: "h-auto px-6 py-3 text-base",
    },
    color: {
      light:
        "border border-gray-300 bg-white text-gray-900 focus:ring-4 focus:ring-cyan-300 enabled:hover:bg-gray-100 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-100 dark:focus:ring-neutral-700 dark:enabled:hover:border-neutral-700 dark:enabled:hover:bg-neutral-800",
    },
  },
  badge: {
    root: {
      color: {
        gray: "bg-gray-100 text-gray-800 group-hover:bg-gray-200 dark:border dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200 dark:group-hover:bg-neutral-800",
      },
    },
  },
  pagination: {
    pages: {
      previous: {
        base: "ml-0 rounded-l-lg border border-gray-300 bg-white px-3 py-2 leading-tight text-gray-500 enabled:hover:bg-gray-100 enabled:hover:text-gray-700 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-400 enabled:dark:hover:bg-neutral-900 enabled:dark:hover:text-white",
      },
      next: {
        base: "rounded-r-lg border border-gray-300 bg-white px-3 py-2 leading-tight text-gray-500 enabled:hover:bg-gray-100 enabled:hover:text-gray-700 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-400 enabled:dark:hover:bg-neutral-900 enabled:dark:hover:text-white",
      },
      selector: {
        base: "w-12 border border-gray-300 bg-white py-2 leading-tight text-gray-500 enabled:hover:bg-gray-100 enabled:hover:text-gray-700 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-400 enabled:dark:hover:bg-neutral-900 enabled:dark:hover:text-white",
        active:
          "bg-cyan-50 text-cyan-600 hover:bg-cyan-100 hover:text-cyan-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white",
      },
    },
  },
  tabs: {
    tablist: {
      variant: {
        underline: "-mb-px flex-wrap border-b border-gray-200 dark:border-neutral-800",
      },
    },
  },
  drawer: {
    root: {
      base: "fixed z-40 overflow-y-auto bg-white p-4 transition-transform dark:border-r dark:border-neutral-800 dark:bg-neutral-950",
      backdrop: "fixed inset-0 z-30 bg-gray-900/50 dark:bg-black/80",
    },
    header: {
      inner: {
        titleText:
          "mb-3 inline-flex items-center text-base font-semibold text-gray-800 dark:text-neutral-100",
        closeButton:
          "absolute end-2.5 top-2.5 flex h-8 w-8 items-center justify-center rounded-lg bg-transparent text-sm text-gray-600 hover:bg-gray-200 hover:text-gray-900 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-white",
      },
    },
  },
  navbar: {
    root: {
      base: "bg-white px-2.5 py-2 dark:border-neutral-800 dark:bg-neutral-950 sm:px-3",
      inner: {
        base: "mx-auto flex w-full items-center justify-between gap-2",
      },
    },
  },
  accordion: {
    root: {
      base: "divide-y divide-gray-200 border-gray-200 dark:divide-neutral-800 dark:border-neutral-800",
    },
    title: {
      base: "flex w-full items-center justify-between px-2.5 py-1.5 text-left text-xs font-medium text-gray-600 dark:text-neutral-400",
      arrow: {
        base: "h-4 w-4 shrink-0",
      },
      flush: {
        on: "bg-transparent dark:bg-transparent hover:text-gray-900 dark:hover:text-neutral-200",
      },
      open: {
        on: "bg-gray-50/70 text-gray-900 dark:bg-neutral-900/60 dark:text-neutral-100",
      },
    },
    content: {
      base: "px-2.5 py-2 dark:bg-black/40",
    },
  },
});
