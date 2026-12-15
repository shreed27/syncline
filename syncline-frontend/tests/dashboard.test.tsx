/** The paths a customer can't do without, clicked through the real screens on the demo backend. */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Api } from "../src/dashboard/lib/api";

type Call = [name: string, data: Record<string, unknown>];
let calls: Call[];

/** Signed in, on one screen, with a fresh backend. `answer` can stand in for the server's reply to a call. */
async function open(route: string, answer: (name: string, data: Record<string, unknown>) => unknown = () => undefined) {
  vi.resetModules();
  calls = [];
  const { getApi } = await import("../src/dashboard/lib/api");
  const api: Api = await getApi();
  expect(api.demo).toBe(true);
  const real = api.call.bind(api);
  api.call = (async (name: string, data: Record<string, unknown>) => {
    calls.push([name, data]);
    const a = answer(name, data);
    if (a instanceof Error) throw a;
    return a === undefined ? real(name, data) : a;
  }) as Api["call"];
  await api.signInWithGoogle();
  window.location.hash = `#/${route}`;
  const { StoreProvider } = await import("../src/dashboard/lib/store");
  const { default: App } = await import("../src/dashboard/App");
  render(<StoreProvider><App /></StoreProvider>);
  return userEvent.setup();
}
const sent = (name: string) => calls.filter(([n]) => n === name).map(([, d]) => d);
const FLAG = /Default checkout timeout/;

async function openFlag(user: ReturnType<typeof userEvent.setup>) {
  const row = (await screen.findAllByText(FLAG))[0];
  await user.click(row);
  return screen.findByRole("heading", { level: 2, name: FLAG });
}

describe("fixing a flag", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("opens a pull request with the fix and links to it", async () => {
    const user = await open("flags");
    await openFlag(user);
    await user.click(await screen.findByRole("button", { name: /open fix pr/i }));
    const link = await screen.findByRole("link", { name: /view pr #\d+/i });
    expect(link.getAttribute("href")).toMatch(/^https:\/\/github\.com\/.+\/pull\/\d+$/);
    expect(sent("openPr")).toHaveLength(1);
    expect(sent("openPr")[0].flagId).toBeTruthy();
    expect(screen.queryByRole("button", { name: /open fix pr/i })).toBeNull(); // can't be opened twice
  });

  it("shows what went wrong when the pull request fails, and lets you try again", async () => {
    const user = await open("flags", (n) => (n === "openPr" ? new Error("That text has already changed on the page.") : undefined));
    await openFlag(user);
    await user.click(await screen.findByRole("button", { name: /open fix pr/i }));
    expect(await screen.findByText(/already changed on the page/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /open fix pr/i }).hasAttribute("disabled")).toBe(false);
  });

  it("asks why before dismissing, and sends the reason", async () => {
    const user = await open("flags");
    await openFlag(user);
    await user.click(await screen.findByRole("button", { name: "Dismiss" }));
    await user.click(screen.getByRole("radio", { name: "The docs are right" }));
    await user.click(screen.getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(sent("setFlagStatus")[0]).toMatchObject({ status: "dismissed", reason: "not_wrong" }));
  });

  it("shows an agent's answers before and after the fix", async () => {
    const user = await open("flags");
    await openFlag(user);
    await user.click(await screen.findByText("Tested with an agent"));
    await user.click(await screen.findByRole("button", { name: "Run the test" }));
    expect(await screen.findByText(/This is sample data/)).toBeTruthy(); // the demo never makes up a result
  });
});

describe("connecting an AI", () => {
  const ai = () => screen.findByRole("region", { name: "AI" });
  const form = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(await within(await ai()).findByRole("button", { name: "Change" }));
    return screen.findByLabelText("API key");
  };

  it("works with any provider's key and model, and never shows the key again", async () => {
    const user = await open("settings", (n) => (n === "aiModels" ? { models: ["openai/gpt-oss-120b", "some/new-model"] } : undefined));
    const key = await form(user);
    await user.type(key, "gsk_test_key_abcd");
    expect((screen.getByLabelText("Provider") as HTMLSelectElement).value).toBe("groq"); // told from the key
    await user.click(screen.getByRole("button", { name: "Continue" }));
    const model = await screen.findByLabelText("Model");
    await user.type(model, "some/new-model");
    expect(screen.getByText(/haven't tested this model/)).toBeTruthy();
    await user.clear(model);
    await user.type(model, "openai/gpt-oss-120b");
    expect(screen.getByText(/found 11 of 12 docs mistakes/)).toBeTruthy();
    await user.click(within(await ai()).getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(sent("saveSettings")[0]).toMatchObject({ ai: { provider: "groq", key: "gsk_test_key_abcd", model: "openai/gpt-oss-120b" } }));
    expect(await screen.findByText(/…abcd/)).toBeTruthy();
    expect(document.body.innerHTML).not.toContain("gsk_test_key_abcd");
  });

  it("says why a key was refused and keeps the form open", async () => {
    const user = await open("settings", (n) => (n === "aiModels" ? new Error("Groq didn't accept that key.") : undefined));
    await user.type(await form(user), "gsk_bad");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Groq didn't accept that key.");
    expect(screen.getByLabelText("API key")).toBeTruthy();
    expect(sent("saveSettings")).toHaveLength(0);
  });

  it("asks for an address when the provider isn't listed", async () => {
    const user = await open("settings", (n) => (n === "aiModels" ? { models: [] } : undefined));
    const key = await form(user);
    await user.selectOptions(screen.getByLabelText("Provider"), "custom");
    await user.type(key, "k");
    expect(screen.getByRole("button", { name: "Continue" }).hasAttribute("disabled")).toBe(true);
    await user.type(screen.getByLabelText("API URL"), "https://ai.example.com/v1");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(sent("aiModels")[0]).toMatchObject({ ai: { provider: "custom", baseUrl: "https://ai.example.com/v1", format: "openai" } }));
  });
});

describe("getting in", () => {
  it("shows the waitlist, not a blank page, when the server can't be reached", async () => {
    vi.resetModules();
    const { getApi } = await import("../src/dashboard/lib/api");
    const api = await getApi();
    api.bootstrap = () => Promise.reject(new Error("down"));
    await api.signInWithGoogle();
    const { StoreProvider } = await import("../src/dashboard/lib/store");
    const { default: App } = await import("../src/dashboard/App");
    render(<StoreProvider><App /></StoreProvider>);
    expect(await screen.findByText(/opening workspaces in small batches/)).toBeTruthy();
    expect(await screen.findByText(/couldn't save your place/)).toBeTruthy(); // never claims a place it didn't save
    expect(screen.queryByText("You're on the list")).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("starts a check from the overview", async () => {
    const user = await open("overview");
    const main = await screen.findByRole("main");
    await user.click((await within(main).findAllByRole("button", { name: /run|check now/i }))[0]);
    await waitFor(() => expect(sent("runNow").length).toBeGreaterThan(0));
  });
});
