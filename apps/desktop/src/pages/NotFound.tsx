import { ArrowLeft, Compass } from "lucide-react";
import { Link } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";

export function NotFound() {
  return (
    <div className="flex h-full flex-col">
      <PageHeader eyebrow="404" title="Page not found" description="The route you requested does not exist in this workspace." />
      <div className="flex flex-1 items-center justify-center p-6">
        <EmptyState
          icon={Compass}
          title="Nothing at this address"
          description="Return to the dashboard or open the command palette to jump somewhere else."
          action={
            <Link to="/" className="btn btn-primary">
              <ArrowLeft size={13} /> Back to dashboard
            </Link>
          }
        />
      </div>
    </div>
  );
}
