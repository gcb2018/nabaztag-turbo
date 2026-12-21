import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTs,
  globalIgnores([".next/**", "out/**", "build/**", "brain/**", "next-env.d.ts"]),
  {
    rules: {
      // Loading data in an effect and storing it is intentional here, as in training-hub.
      "react-hooks/set-state-in-effect": "off",
    },
  },
]);
