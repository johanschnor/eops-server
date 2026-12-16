// Compiled against Business Central 29 symbols (al compile, CodeCop, PerTenantExtensionCop, UICop): no errors.
// When and where each production order runs: the routing lines with their work center and start and end.
page 50105 "EOPS Prod. Order Routing API"
{
    PageType = API;
    APIPublisher = 'eops';
    APIGroup = 'planning';
    APIVersion = 'v1.0';
    EntityName = 'prodOrderRoutingLine';
    EntitySetName = 'prodOrderRoutingLines';
    SourceTable = "Prod. Order Routing Line";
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
                field(prodOrderNumber; Rec."Prod. Order No.") { }
                field(routingReferenceNumber; Rec."Routing Reference No.") { }
                field(operationNumber; Rec."Operation No.") { }
                field(type; Rec.Type) { }
                field(number; Rec."No.") { }
                field(workCenterNumber; Rec."Work Center No.") { }
                field(startingDateTime; Rec."Starting Date-Time") { }
                field(endingDateTime; Rec."Ending Date-Time") { }
                field(setupTime; Rec."Setup Time") { }
                field(runTime; Rec."Run Time") { }
            }
        }
    }
}
