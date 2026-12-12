import type { UserProfile } from "@/lib/types";

function uniqueEntries(values: string[]) {
  const entries = new Map<string, string>();
  for (const value of values) {
    const clean = value.trim();
    const key = clean.toLocaleLowerCase().replace(/[.!?]+$/, "").replace(/\s+/g, " ");
    if (key && !entries.has(key)) entries.set(key, clean);
  }
  return [...entries.values()];
}

function ProfileList({ title, values }: { title: string; values: string[] }) {
  if (!values.length) return null;
  return (
    <section className="profile-context">
      <h3>{title}</h3>
      <ul>{values.map((value) => <li key={value}>{value}</li>)}</ul>
    </section>
  );
}

export function ProfileCard({ profile, focus }: { profile: UserProfile; focus: string }) {
  const values = uniqueEntries(profile.coreValues);
  const worries = uniqueEntries(profile.fears);
  const tensions = uniqueEntries(profile.hiddenTensions);
  const hasDetails = tensions.length > 0 || profile.decisionStyle || values.length > 5 || worries.length > 3;

  return (
    <article className="starting-profile">
      <div className="starting-summary">
        <p className="starting-label">Your decision</p>
        <h2>{profile.currentDilemma || focus}</h2>
        {profile.selfNarrative ? <p className="starting-narrative">{profile.selfNarrative}</p> : null}
      </div>

      {values.length || worries.length ? (
        <div className="profile-context-grid">
          {values.length ? (
            <section className="profile-context profile-values">
              <h3>What matters to you</h3>
              <ul>{values.slice(0, 5).map((value) => <li key={value}>{value}</li>)}</ul>
            </section>
          ) : null}
          <ProfileList title="What you’re weighing" values={worries.slice(0, 3)} />
        </div>
      ) : null}

      {hasDetails ? (
        <details className="profile-details">
          <summary>More about your profile</summary>
          {profile.decisionStyle ? <section className="profile-context"><h3>How you decide</h3><p>{profile.decisionStyle}</p></section> : null}
          <ProfileList title="Trade-offs you’re considering" values={tensions} />
          <ProfileList title="Other values" values={values.slice(5)} />
          <ProfileList title="Other concerns" values={worries.slice(3)} />
        </details>
      ) : null}
    </article>
  );
}
