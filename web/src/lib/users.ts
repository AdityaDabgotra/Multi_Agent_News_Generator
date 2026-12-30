import type { Collection } from "mongodb";
import { getDb } from "./mongodb";
import { comparePassword, hashPassword } from "./password";

type NewUser = { username: string; email: string; passwordHash: string; createdAt: Date; emailVerified: boolean };

let ready: Promise<Collection<NewUser>> | null = null;

/** The users collection, with a unique index on email so two accounts can never share one. */
function users(): Promise<Collection<NewUser>> {
  ready ??= getDb()
    .then(async (db) => {
      const collection = db.collection<NewUser>("users");
      await collection.createIndex({ email: 1 }, { unique: true });
      return collection;
    })
    .catch((error) => {
      ready = null;
      throw error;
    });
  return ready;
}

export async function createUser(input: {
  username: string;
  email: string;
  password: string;
  emailVerified: boolean;
}): Promise<{ ok: true; id: string } | { ok: false; reason: "exists" }> {
  const collection = await users();
  const passwordHash = await hashPassword(input.password); // the plain password is never stored
  try {
    const result = await collection.insertOne({
      username: input.username,
      email: input.email,
      passwordHash,
      emailVerified: input.emailVerified,
      createdAt: new Date(),
    });
    return { ok: true, id: result.insertedId.toString() };
  } catch (error) {
    if ((error as { code?: number }).code !== 11000) throw error;
    // Existing accounts can prove ownership with an invite AND their original password.
    if (input.emailVerified) {
      const user = await collection.findOne({ email: input.email, emailVerified: { $ne: true } });
      if (user && await comparePassword(input.password, user.passwordHash)) {
        const result = await collection.updateOne(
          { _id: user._id, email: input.email, passwordHash: user.passwordHash },
          { $set: { emailVerified: true } },
        );
        if (result.matchedCount) return { ok: true, id: user._id.toString() };
      }
    }
    return { ok: false, reason: "exists" };
  }
}

let decoy: Promise<string> | null = null;

/**
 * Checks an email and password. An unknown email still runs a bcrypt comparison, so the response
 * time does not reveal whether the account exists.
 */
export async function verifyCredentials(
  email: string,
  password: string,
): Promise<{ id: string; username: string; email: string } | null> {
  const collection = await users();
  const user = await collection.findOne({ email });
  decoy ??= hashPassword("meridian-decoy-password");
  const matches = await comparePassword(password, user?.passwordHash ?? (await decoy));
  if (!user || !matches || (process.env.NODE_ENV === "production" && user.emailVerified !== true)) return null;
  return { id: user._id.toString(), username: user.username, email: user.email };
}
