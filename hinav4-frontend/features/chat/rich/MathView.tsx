import type { ReactNode } from "react";

type MathNode =
  | { type: "text"; value: string }
  | { type: "group"; children: MathNode[] }
  | { type: "script"; base: MathNode; sub?: MathNode[]; sup?: MathNode[] }
  | { type: "fraction"; numerator: MathNode[]; denominator: MathNode[] }
  | { type: "root"; children: MathNode[] };

const SYMBOLS: Record<string, string> = {
  alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", theta: "θ", lambda: "λ",
  mu: "μ", pi: "π", sigma: "σ", phi: "φ", omega: "ω", Gamma: "Γ", Delta: "Δ", Theta: "Θ",
  Lambda: "Λ", Pi: "Π", Sigma: "Σ", Phi: "Φ", Omega: "Ω", cdot: "·", cdots: "⋯", ldots: "…",
  dots: "…", times: "×", pm: "±", le: "≤", leq: "≤", ge: "≥", geq: "≥", neq: "≠", approx: "≈",
  infty: "∞", to: "→", rightarrow: "→", leftarrow: "←", sum: "∑", prod: "∏", int: "∫", in: "∈",
  notin: "∉", forall: "∀", exists: "∃", degree: "°", ell: "ℓ", partial: "∂", nabla: "∇",
  lbrace: "{", rbrace: "}", lvert: "|", rvert: "|", vert: "|", quad: "　", qquad: "　　",
};

function readGroup(source: string, start: number): { children: MathNode[]; next: number } {
  let index = start;
  if (source[index] !== "{") {
    if (index >= source.length) return { children: [], next: index };
    const atom = readAtom(source, index);
    return { children: [atom.node], next: atom.next };
  }
  index++;
  const children = parseExpression(source, () => index, (next) => { index = next; }, true);
  if (source[index] === "}") index++;
  return { children, next: index };
}

function readAtom(source: string, start: number): { node: MathNode; next: number } {
  const char = source[start];
  if (char === "{") {
    const group = readGroup(source, start);
    return { node: { type: "group", children: group.children }, next: group.next };
  }
  if (char !== "\\") return { node: { type: "text", value: char }, next: start + 1 };

  let index = start + 1;
  const command = source.slice(index).match(/^[A-Za-z]+/)?.[0];
  if (!command) {
    const escaped = source[index] ?? "\\";
    return { node: { type: "text", value: escaped }, next: Math.min(source.length, index + 1) };
  }
  index += command.length;
  if (command === "frac" || command === "dfrac" || command === "tfrac") {
    const numerator = readGroup(source, index);
    const denominator = readGroup(source, numerator.next);
    return { node: { type: "fraction", numerator: numerator.children, denominator: denominator.children }, next: denominator.next };
  }
  if (command === "sqrt") {
    const radicand = readGroup(source, index);
    return { node: { type: "root", children: radicand.children }, next: radicand.next };
  }
  if (["text", "mathrm", "mathbf", "mathit", "operatorname"].includes(command)) {
    const body = readGroup(source, index);
    return { node: { type: "group", children: body.children }, next: body.next };
  }
  if (["left", "right", "displaystyle", "textstyle"].includes(command)) {
    while (source[index] === " ") index++;
    return readAtom(source, index);
  }
  if ([",", ";", ":", "!"].includes(command)) {
    return { node: { type: "text", value: command === "!" ? "" : " " }, next: index };
  }
  return { node: { type: "text", value: SYMBOLS[command] ?? command }, next: index };
}

function parseExpression(
  source: string,
  getIndex: () => number,
  setIndex: (index: number) => void,
  stopAtBrace = false,
): MathNode[] {
  const nodes: MathNode[] = [];
  let index = getIndex();
  while (index < source.length) {
    const char = source[index];
    if (stopAtBrace && char === "}") break;
    if (char === "_" || char === "^") {
      const argument = readGroup(source, index + 1);
      const previous = nodes.pop();
      if (!previous) nodes.push({ type: "text", value: char });
      else if (previous.type === "script") previous[char === "_" ? "sub" : "sup"] = argument.children;
      else nodes.push({
        type: "script",
        base: previous,
        ...(char === "_" ? { sub: argument.children } : { sup: argument.children }),
      });
      index = argument.next;
      setIndex(index);
      continue;
    }
    const atom = readAtom(source, index);
    nodes.push(atom.node);
    index = atom.next;
    setIndex(index);
  }
  setIndex(index);
  return nodes;
}

function parseMath(source: string): MathNode[] {
  let index = 0;
  return parseExpression(source, () => index, (next) => { index = next; });
}

function renderNodes(nodes: MathNode[]): ReactNode[] {
  return nodes.map((node, index) => {
    if (node.type === "text") return <span key={index}>{node.value}</span>;
    if (node.type === "group") return <span key={index}>{renderNodes(node.children)}</span>;
    if (node.type === "fraction") return <span key={index} className="math-fraction"><span>{renderNodes(node.numerator)}</span><span>{renderNodes(node.denominator)}</span></span>;
    if (node.type === "root") return <span key={index} className="math-root"><span aria-hidden="true">√</span><span className="math-radicand">{renderNodes(node.children)}</span></span>;
    return <span key={index} className="math-script">
      <span>{renderNodes([node.base])}</span>
      {node.sub && <sub>{renderNodes(node.sub)}</sub>}
      {node.sup && <sup>{renderNodes(node.sup)}</sup>}
    </span>;
  });
}

export function MathView({ source, display = false }: { source: string; display?: boolean }) {
  const Tag = display ? "div" : "span";
  return <Tag className={display ? "math-display" : "math-inline"} aria-label={source}>{renderNodes(parseMath(source))}</Tag>;
}
