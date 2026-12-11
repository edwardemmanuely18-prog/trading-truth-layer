import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    ".next-*/**",
    ".next-*/",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // Retained V1 / historical backup artifacts; not part of the active V2 UI.
    "src/components/Navbar.phase1.backup.tsx",
    "src/components/Navbar.pre-institutional.tsx",
    "src/hooks/useWorkspaceEntitlements.ts",
  ]),
]);

export default eslintConfig;
