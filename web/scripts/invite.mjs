import { createInvitation } from "../src/lib/invitation.ts";
import { normalizeEmail, validateEmail } from "../src/lib/validation.ts";
import { isAllowed } from "../src/lib/allowlist.ts";

const email = normalizeEmail(process.argv[2]);
if (validateEmail(email) || !isAllowed(email, { ...process.env, NODE_ENV: "production" })) {
  throw new Error("Supply an email on the production allowlist.");
}
console.log(createInvitation(process.env.NEXTAUTH_SECRET ?? "", email));
