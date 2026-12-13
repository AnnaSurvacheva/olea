import { DatabaseSync } from "node:sqlite";
import { readFileSync, mkdirSync, renameSync, rmSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { normalizeSearchText } from "../src/features/library/search-text.mjs";

const directory = "content/library";
const output = ".olea/library.sqlite";
const staging = output + "." + process.pid;
const locales = Object.keys(JSON.parse(readFileSync("src/lib/i18n/locales.json", "utf8")));
const topicFields = ["title", "description"];
const questionFields = ["title", "explanation", "causes", "daily", "action", "reflection"];

function localized(item, fields, path) {
  return fields.map(field => {
    for (const locale of locales) {
      const value = item[field]?.[locale];
      if (typeof value !== "string" || !value.trim()) {
        throw new Error(`Missing ${locale} translation for ${path} (${field})`);
      }
      if (/[⁇�]/u.test(value)) {
        throw new Error(`Invalid punctuation in ${locale} translation for ${path} (${field})`);
      }
    }
    return JSON.stringify(item[field]);
  });
}

function slug(value) {
  if (typeof value !== "string" || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(value)) {
    throw new Error(`Invalid library slug: ${value}`);
  }
  return value;
}

mkdirSync(".olea", { recursive: true });
const db = new DatabaseSync(staging);
try {
  db.exec(`
    CREATE TABLE category (slug TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL);
    CREATE TABLE section (category TEXT NOT NULL REFERENCES category(slug), slug TEXT NOT NULL, title TEXT NOT NULL,
      description TEXT NOT NULL, PRIMARY KEY (category, slug));
    CREATE TABLE question (category TEXT NOT NULL, section TEXT NOT NULL, slug TEXT NOT NULL, title TEXT NOT NULL,
      explanation TEXT NOT NULL, causes TEXT NOT NULL, daily TEXT NOT NULL, action TEXT NOT NULL, reflection TEXT NOT NULL,
      FOREIGN KEY(category, section) REFERENCES section(category, slug), PRIMARY KEY(category, section, slug));
    CREATE UNIQUE INDEX question_english_title ON question(json_extract(title, '$.en'));
    CREATE TABLE question_search (locale TEXT NOT NULL, category TEXT NOT NULL, section TEXT NOT NULL, slug TEXT NOT NULL,
      category_title TEXT NOT NULL, section_title TEXT NOT NULL, title TEXT NOT NULL, normalized_title TEXT NOT NULL,
      haystack TEXT NOT NULL, FOREIGN KEY(category, section, slug) REFERENCES question(category, section, slug),
      PRIMARY KEY(locale, category, section, slug));
    BEGIN;
  `);
  const insertCategory = db.prepare("INSERT INTO category VALUES (?,?,?)");
  const insertSection = db.prepare("INSERT INTO section VALUES (?,?,?,?)");
  const insertQuestion = db.prepare("INSERT INTO question VALUES (?,?,?,?,?,?,?,?,?)");
  const insertSearch = db.prepare("INSERT INTO question_search VALUES (?,?,?,?,?,?,?,?,?)");
  const categories = readdirSync(directory).filter(file => file.endsWith(".json"))
    .map(file => JSON.parse(readFileSync(join(directory, file), "utf8")))
    .sort((a, b) => a.order - b.order);
  for (const category of categories) {
    const categorySlug = slug(category.slug);
    insertCategory.run(categorySlug, ...localized(category, topicFields, categorySlug));
    for (const section of category.sections) {
      const sectionSlug = slug(section.slug);
      const sectionPath = `${categorySlug}/${sectionSlug}`;
      insertSection.run(categorySlug, sectionSlug, ...localized(section, topicFields, sectionPath));
      if (section.questions.length < 15) throw new Error(`Incomplete collection: ${sectionPath}`);
      for (const question of section.questions) {
        const questionSlug = slug(question.slug);
        insertQuestion.run(categorySlug, sectionSlug, questionSlug,
          ...localized(question, questionFields, `${sectionPath}/${questionSlug}`));
        for (const locale of locales) {
          const categoryTitle = category.title[locale];
          const sectionTitle = section.title[locale];
          const fields = questionFields.map(field => question[field][locale]);
          const haystack = normalizeSearchText([categoryTitle, sectionTitle, ...fields].join(" "), locale);
          insertSearch.run(locale, categorySlug, sectionSlug, questionSlug, categoryTitle, sectionTitle,
            fields[0], normalizeSearchText(fields[0], locale), haystack);
        }
      }
    }
  }
  db.exec("COMMIT");
  db.close();
  renameSync(staging, output);
} finally {
  if (db.isOpen) db.close();
  rmSync(staging, { force: true });
}
