import type { Collection } from "mongodb";
import { getDb } from "./mongodb";
import { comparePassword, hashPassword } from "./password";

type NewUser = { username: string; email: string; passwordHash: string; createdAt: Date };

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
}): Promise<{ ok: true; id: string } | { ok: false; reason: "exists" }> {
  const collection = await users();
  const passwordHash = await hashPassword(input.password); // the plain password is never stored
  try {
    const result = await collection.insertOne({
      username: input.username,
      email: input.email,
      passwordHash,
      createdAt: new Date(),
    });
    return { ok: true, id: result.insertedId.toString() };
  } catch (error) {
    if ((error as { code?: number }).code === 11000) return { ok: false, reason: "exists" };
    throw error;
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
  return user && matches ? { id: user._id.toString(), username: user.username, email: user.email } : null;
}
