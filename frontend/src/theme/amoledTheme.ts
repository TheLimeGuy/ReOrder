import type { CustomFlowbiteTheme } from "flowbite-react";

/**
 * Flowbite theme overrides for true AMOLED black (#000000) and near-black
 * elevated surfaces in dark mode, replacing default slate/gray-800 backgrounds.
 */
export const amoledTheme: CustomFlowbiteTheme = {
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
      striped:
        "odd:bg-white even:bg-gray-50 odd:dark:bg-black even:dark:bg-neutral-950",
    },
  },
  modal: {
    root: {
      show: {
        on: "flex bg-gray-900 bg-opacity-50 dark:bg-black/80",
      },
    },
    content: {
      inner:
        "relative flex max-h-[90dvh] flex-col rounded-lg bg-white shadow dark:border dark:border-neutral-800 dark:bg-neutral-950",
    },
    header: {
      base: "flex items-start justify-between rounded-t border-b p-5 dark:border-neutral-800",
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
        },
      },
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
    field: {
      input: {
        colors: {
          gray: "border-gray-300 bg-gray-50 text-gray-900 focus:border-cyan-500 focus:ring-cyan-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-300 dark:placeholder-neutral-500 dark:focus:border-blue-500 dark:focus:ring-blue-500",
        },
      },
    },
  },
  button: {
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
        underline:
          "-mb-px flex-wrap border-b border-gray-200 dark:border-neutral-800",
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
};
