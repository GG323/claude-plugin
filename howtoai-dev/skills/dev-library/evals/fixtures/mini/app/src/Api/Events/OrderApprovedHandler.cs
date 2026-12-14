namespace Mini.Api.Events;

public class OrderApprovedEvent { public OrderApprovedEvent(int id) { } }

public class OrderApprovedHandler : IIntegrationEventHandler<OrderApprovedEvent>
{
    public Task Handle(OrderApprovedEvent e) => Task.CompletedTask;
}
