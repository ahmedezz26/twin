import { defineConfig } from "@neon/config/v1";

export default defineConfig({
  // Not in .env: the backend reads that file, and on the laptop it must never use the live database by accident
  envFiles: [".env.neon"],
  // Sign-in is our own (backend/auth.py)
  auth: false,
  // Branch policy: per-branch tuning
  branch: (branch) => {
    if (branch.isDefault) {
      // Default branch: no overrides, uses project defaults
      return {};
    }
    if (!branch.exists) {
      // New non-default branches: auto-expire
      // Run `neon checkout <name>` to create a new branch with these settings
      return { ttl: "7d" };
    }
    // Existing branch: no changes
    return {};
  },
});
