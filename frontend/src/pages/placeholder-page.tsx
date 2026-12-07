import { Card } from "../components/ui/card";

interface PlaceholderPageProps {
  title: string;
  description: string;
}

export function PlaceholderPage({ title, description }: PlaceholderPageProps) {
  return (
    <div className="space-y-4">
      <div>
        <p className="text-sm text-zinc-500">DecisionMind AI</p>
        <h1 className="mt-1 text-2xl font-semibold">{title}</h1>
      </div>
      <Card className="min-h-52 p-6">
        <p className="text-sm text-zinc-600">{description}</p>
      </Card>
    </div>
  );
}
