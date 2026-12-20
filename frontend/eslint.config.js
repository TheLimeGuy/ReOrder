import js from "@eslint/js";
import jsxA11y from "eslint-plugin-jsx-a11y";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

const FLOWBITE_RESTRICTED_ELEMENTS = [
  {
    selector: "JSXOpeningElement[name.name='table']",
    message:
      "Use Flowbite React <Table> instead of raw <table> (follow official Flowbite React docs).",
  },
  {
    selector: "JSXOpeningElement[name.name='select']",
    message:
      "Use Flowbite React <Select> instead of raw <select> (follow official Flowbite React docs).",
  },
  {
    selector: "JSXOpeningElement[name.name='textarea']",
    message:
      "Use Flowbite React <Textarea> instead of raw <textarea> (follow official Flowbite React docs).",
  },
  {
    selector: "JSXOpeningElement[name.name='input']",
    message:
      "Use Flowbite React <TextInput>/<Checkbox>/<Radio>/<FileInput> instead of raw <input>, or add an inline disable comment justifying a semantic exception.",
  },
  {
    selector: "JSXOpeningElement[name.name='button']",
    message:
      "Use Flowbite React <Button>/<Toast.Toggle> instead of raw <button>, or add an inline disable comment justifying a semantic/ARIA exception.",
  },
];

export default tseslint.config(
  {
    ignores: ["dist/**", "node_modules/**", "public/**"],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  jsxA11y.flatConfigs.recommended,
  {
    files: ["src/**/*.{ts,tsx}"],
    plugins: {
      "react-hooks": reactHooks,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "@typescript-eslint/no-unused-vars": [
        "error",
        { argsIgnorePattern: "^_", varsIgnorePattern: "^_" },
      ],
      "no-restricted-imports": [
        "error",
        {
          patterns: [
            {
              group: [
                "@mui/*",
                "@chakra-ui/*",
                "antd",
                "antd/*",
                "@headlessui/*",
                "@radix-ui/*",
              ],
              message:
                "Competing UI libraries are banned; use flowbite-react and amoledTheme.ts.",
            },
          ],
        },
      ],
      "no-restricted-syntax": ["error", ...FLOWBITE_RESTRICTED_ELEMENTS],
    },
  },
  {
    files: ["src/__tests__/**/*.{ts,tsx}", "src/test/**/*.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": "off",
    },
  }
);
