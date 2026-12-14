using Microsoft.AspNetCore.Mvc;

namespace Mini.Api.Controllers
{
    /// <summary>Purchase Order endpoints.</summary>
    [ApiController]
    [Route("api/[controller]")]
    public class OrderController : ControllerBase
    {
        private readonly IOrderService _service;

        public OrderController(IOrderService service) { _service = service; }

        [HttpGet("{id}")]
        public IActionResult Get(int id)
        {
            return Ok(_service.LoadOrder(id));
        }

        [HttpPost]
        public IActionResult Post([FromBody] OrderCreationModel model)
        {
            return Ok();
        }

        [HttpPost("{id}/approve")]
        public IActionResult Approve(int id)
        {
            _service.ApproveOrder(id);
            return Ok();
        }
    }
}
