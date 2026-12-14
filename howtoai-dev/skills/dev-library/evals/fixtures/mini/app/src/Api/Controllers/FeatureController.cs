namespace Mini.Api.Controllers;

public class FeatureController : ControllerBase
{
    [HttpGet("ai-enabled")]
    public IActionResult GetSwitches() => Ok();
}
