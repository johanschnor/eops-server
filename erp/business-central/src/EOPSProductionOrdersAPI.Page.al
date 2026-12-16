// Compiled against Business Central 29 symbols (al compile, CodeCop, PerTenantExtensionCop, UICop): no errors.
// The planner's own plan: production orders that are not finished (planned, firm planned, released).
page 50104 "EOPS Production Orders API"
{
    PageType = API;
    APIPublisher = 'eops';
    APIGroup = 'planning';
    APIVersion = 'v1.0';
    EntityName = 'productionOrder';
    EntitySetName = 'productionOrders';
    SourceTable = "Production Order";
    SourceTableView = where(Status = filter(Planned | "Firm Planned" | Released));
    ODataKeyFields = SystemId;
    Editable = false;
    InsertAllowed = false;
    ModifyAllowed = false;
    DeleteAllowed = false;
    DataAccessIntent = ReadOnly;

    layout
    {
        area(Content)
        {
            repeater(Records)
            {
                field(id; Rec.SystemId) { }
                field(status; Rec.Status) { }
                field(number; Rec."No.") { }
                field(description; Rec.Description) { }
                field(sourceType; Rec."Source Type") { }
                field(sourceNumber; Rec."Source No.") { }
                field(quantity; Rec.Quantity) { }
                field(startingDateTime; Rec."Starting Date-Time") { }
                field(endingDateTime; Rec."Ending Date-Time") { }
                field(dueDate; Rec."Due Date") { }
                field(routingNumber; Rec."Routing No.") { }
                field(locationCode; Rec."Location Code") { }
            }
        }
    }
}
